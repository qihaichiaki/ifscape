#define IFSCAPE_MOTION 1
#include "objects.hlsli"
#include "vertex.hlsli"
#include "lighting.hlsli"
#include "material.hlsli"
#include "rays.hlsli"
#include "hit.hlsli"
#include "sky.hlsli"
#include "cloud_trace.hlsli"
#include "radiance.hlsli"

struct WaterFrame {
    float4 grid;
    float4 tide;
    float4 deep;
    float4 shallow;
    float4 foam;
    float4 style;
    float4 wave[4];
    float4 prior[4];
    float4 basin;
    float4 rings[12];
    float4 heights[3];
};
StructuredBuffer<WaterFrame> sea : register(t9);
struct SeaPoint {
    float4 clip : SV_Position;
    centroid float3 world : TEXCOORD0;
    centroid float2 slope : TEXCOORD1;
    float4 old : TEXCOORD2;
    float ripple : TEXCOORD3;
};
// Match scene::rippleSample, including the regularized centre and both
// edges of the time envelope. Return displacement and radial derivative.
float2 ringWave(float d, float t, float speed, float amplitude) {
    if (t<=0 || t>=1.6) return 0;
    float x=d-speed*t;
    if (abs(x)>.85) return 0;
    float gain=amplitude*exp(-18*x*x-1.58*t)*smoothstep(0,.06,t)*smoothstep(0,.42,1.6-t);
    float s,c;
    sincos(29*x,s,c);
    return gain*float2(c,-36*x*c-29*s);
}
SeaPoint SeaVS(uint id : SV_VertexID) {
    float4 grid=sea[0].grid;
    uint sides=uint(grid.x);
    float azimuth=(id%sides)*(2*Pi/grid.x);
    float ring=(id/sides)/grid.y;
    float radius=6*(exp2(grid.z*ring)-1);
    float4 tide=sea[0].tide;
    // The visible horizon is set by the atmosphere, not the camera's
    // object budget. Extend only the outer band. The original grid,
    // spectrum and sampled world heights stay unchanged near the player.
    float altitude=frame.eyeTime.y-tide.x;
    float4 basin=sea[0].basin;
    bool pool=basin.z>0;
    bool distant=!pool && frame.airLUT.x && !frame.ground.w && altitude>0;
    if(distant){
        float dip=-airTangent(min(AtmosphereKm,altitude*frame.airScale.x));
        float limit=max(50,altitude*sqrt(saturate(1-dip*dip))/max(dip,1e-6));
        // Ring identity is integral. A normalized quotient can miss 1
        // by an ulp when division is lowered to reciprocal multiplication.
        radius=(id/sides)==uint(grid.y) ? limit : min(radius,limit);
    }
    float2 radial=float2(cos(azimuth),sin(azimuth));
    float2 xz=pool ? basin.xy+ring*basin.zw*radial : frame.eyeTime.xz+radius*radial;
    float y=tide.x, old=tide.x;
    float2 slope=0;
    // Suppress only frequencies that the rings can no longer resolve.
    float spacing=max(radius*2*Pi/grid.x,(6+radius)*.693147*grid.z/grid.y);
    if (pool) spacing=max(basin.z,basin.w)/grid.y;
    [unroll]
    for (uint j=0;j<4;++j) {
        float4 wave=sea[0].wave[j];
        float h=wave.w*(1-smoothstep(.75,2.8,spacing*length(wave.xy)));
        float phase=dot(xz,wave.xy)+wave.z;
        y+=h*sin(phase);
        slope+=h*cos(phase)*wave.xy;
        old+=h*sin(phase-wave.z+sea[0].prior[j].z);
    }
    float ink=0;
    [loop]
    for (uint m=0; m<uint(sea[0].style.y); ++m) {
        float4 event=sea[0].rings[m];
        float2 delta=xz-event.xy;
        float d=sqrt(dot(delta,delta)+.0009);
        if (d>event.z*event.w+.85) continue;
        float power=sea[0].heights[m/4][m%4];
        float2 wave=ringWave(d,event.z,event.w,power);
        y+=wave.x;
        slope+=wave.y*delta/d;
        old+=ringWave(d,event.z+(frame.previousWind.z-frame.eyeTime.w),event.w,power).x;
        ink+=max(0,wave.x);
    }
    SeaPoint p;
    p.ripple=ink;
    p.slope=slope;
    p.world=float3(xz.x,y,xz.y);
    p.clip=mul(frame.vp,float4(p.world,1));
    // D32 reverse Z. Leave zero reserved for the sky pass, and keep
    // the sloping last band behind all genuinely in-range surfaces.
    if (distant) p.clip.z=max(p.clip.z,p.clip.w*1e-11);
    p.clip.xy+=frame.raster.zw*float2(2,-2)*frame.screen.zw*p.clip.w;
    p.old=mul(frame.previousVP,float4(xz.x,old,xz.y,1));
    return p;
}
float2 seaRotate(float2 x) { return float2(.8*x.x+.6*x.y,-.6*x.x+.8*x.y); }
float2 seaInverse(float2 x) { return float2(.8*x.x-.6*x.y,.6*x.x+.8*x.y); }
float waterRandom(int2 p) {
    uint x=asuint(p.x)*0x9e3779b9u+asuint(p.y)*0x85ebca6bu;
    x=(x^(x>>16))*0x7feb352du;
    x=(x^(x>>15))*0x846ca68bu;
    return (x^(x>>16))*(1.0/4294967296.0);
}
// Analytic gradient in the moving frame of each short wave train.
float3 ripples(float2 p) {
    int2 tile=int2(floor(p));
    float2 f=frac(p);
    float2 u=f*f*(3-2*f);
    float a=waterRandom(tile);
    float b=waterRandom(tile+int2(1,0))-a;
    float c=waterRandom(tile+int2(0,1))-a;
    float d=waterRandom(tile+1)-a-b-c;
    return float3(a+b*u.x+c*u.y+d*u.x*u.y,6*f*(1-f)*(float2(b,c)+d*u.yx));
}
float3 localWater(float3 world,float3 v,float3 n,float3 base,float rough,float3 dx,float3 dy,
                  uint3 cells,bool traced) {
    float3 direct=0;
    [loop]
    for (uint word=0;word<frame.lightGrid.z;++word) {
        uint mask=lightBits(cells,word);
        [loop]
        while (mask) {
            uint k=word*32+firstbitlow(mask);
            mask&=mask-1;
            float3 l;
            float3 energy=localRadiance(lights[k],world,l);
            if (dot(n,l)<=0 || !any(energy>0)) continue;
            energy*=cookieFilter(lights[k],world,dx,dy);
            if (traced && lights[k].volume.x>0 && any(energy>0))
                energy*=visibility(world,l,distance(lights[k].origin.xyz,world));
            direct+=lighting(n,v,l,base,.02037,rough)*energy;
        }
    }
    return direct;
}
float eyeZ(SeaPoint i);
[earlydepthstencil]
float2 SeaShadePS(SeaPoint i) : SV_Target {
    float shadow=dot(luma,diskVisibility(i.world,frame.sunDir.xyz,frame.traceSettings.y,
                         solarRadius()*frame.traceSettings.x,i.clip.xy,0));
    return float2(shadow,min(65504,eyeZ(i)));
}
// The screen-space slope of reciprocal depth is constant on a triangle.
// Reject samples on the far side of a crest during upsampling.
float3 waterSun(SeaPoint i, float z) {
    uint slot=uint(sea[0].grid.w);
    if (!slot) return visibility(i.world,frame.sunDir.xyz,frame.traceSettings.y);
    Texture2D<float2> tex=ResourceDescriptorHeap[slot];
    uint w,h;
    tex.GetDimensions(w,h);
    float2 size=float2(w,h);
    float2 pixel=(i.clip.xy-frame.raster.xy)*frame.screen.zw*size-.5;
    float2 slope=float2(ddx(z),ddy(z))*frame.screen.xy/(z*size);
    int2 base=int2(floor(pixel+.5));
    float2 accum=0;
    [unroll]
    for (int y=-1;y<=1;++y) {
        [unroll]
        for (int x=-1;x<=1;++x) {
            int2 p=base+int2(x,y);
            float2 sample=tex[clamp(p,0,int2(w,h)-1)];
            float2 delta=p-pixel;
            float ratio=dot(slope,delta);
            float error=frame.ground.w ? sample.y/z-1-ratio : sample.y/z*(1-ratio)-1;
            float importance=exp2(-1.5*dot(delta,delta)-64*abs(error));
            if (sample.y>0) accum+=importance*float2(sample.x,1);
        }
    }
    if (accum.y<.01) return visibility(i.world,frame.sunDir.xyz,frame.traceSettings.y);
    return accum.x/accum.y;
}
// A ray sees the stable placement index directly. Evaluate the previous
// triangle at the same barycentrics. Project *both* points with the prior
// camera, so the motion of the water already includes the camera exactly once.
float2 submergedMotion(PathContact hit,float3 world) {
    if (hit.id>=frame.counts.w) return 0;
    MotionData m=prior[hit.id];
    if (!m.surface.z || !m.surface.w) return 0;
    DrawData item=draws[hit.id];
    if (item.flags.w && !(hit.instance & WindTrace)) m.surface.x=0;
    uint index=hit.instance & ~WindTrace;
    ByteAddressBuffer geometry=ResourceDescriptorHeap[NonUniformResourceIndex(item.geometry.x)];
    uint3 ids=geometry.Load3(item.geometry.z+hit.primitive*12);
    float4 before=priorVertex(item,m,ids.x,index)*(1-hit.bary.x-hit.bary.y)
                 +priorVertex(item,m,ids.y,index)*hit.bary.x
                 +priorVertex(item,m,ids.z,index)*hit.bary.y;
    float4 now=mul(frame.previousVP,float4(world,1));
    if (min(now.w,before.w)<.001) return 0;
    return (before.xy/before.w-now.xy/now.w)*float2(.5,-.5)*frame.screen.xy;
}
float3 oceanColor(SeaPoint i,float depth,bool traced,bool moving,out float3 objectMotion) {
    objectMotion=0;
    float4 tide=sea[0].tide;
    float clarity=sea[0].deep.w;
    float foamWidth=sea[0].shallow.w;
    float mirrors=sea[0].foam.w;
    float3 world=i.world;
    float3 dx=ddx(world), dy=ddy(world);
    float3 v=eyeVector(world);
    float t=tide.w;
    float2 p=world.xz/tide.z;
    float pixel=max(length(dx),length(dy))/tide.z;
    float3 a=ripples(p*float2(.65,1.32)+t*float2(.28,.51));
    float3 b=ripples(seaRotate(p)*float2(1.73,3.12)-t*float2(.43,1.16));
    float3 c=ripples(p*float2(4.23,7.11)+t*float2(.86,1.74));
    float2 ds=a.yz*float2(.023,.048)*(1-smoothstep(.30,1.0,pixel));
    ds+=seaInverse(b.yz*float2(.016,.031))*(1-smoothstep(.12,.37,pixel));
    ds+=c.yz*float2(.012,.021)*(1-smoothstep(.055,.16,pixel));
    float2 flow=airflow(world.xz,frame.eyeTime.w,frame.fogWind.zw,frame.breeze.x);
    float air=lerp(1,clamp(.38+.71*length(flow),.36,2),frame.breeze.x);
    float variance=min(1.8,tide.y*4)*air;
    if (sea[0].basin.z>0) variance=max(variance,.32*air);
    float2 slope=i.slope+ds*variance;
    float3 n=normalize(float3(-slope.x,1,-slope.y));
    // A microfacet facing away from the eye cannot send a ray into
    // the sea for the reflected component.
    float nv=saturate(dot(n,v));
    float3 reflected=reflect(-v,n);
    reflected.y=abs(reflected.y);
    float3 refracted=refract(-v,n,.75019);
    float reach=min(frame.lens.y,max(foamWidth*2,6*clarity));
    float spread=2*frame.screen.w/max(.001,length(frame.vp[1].xyz));
    float width=spread*(frame.ground.w ? 1 : depth);
    float cone=frame.ground.w ? 0 : spread;
    float4 bed=0;
    if (traced) {
        PathContact hit;
        bed=followLight(lightPath(world,refracted,width,cone),reach,false,hit);
        // Near the horizon or in deep water the reflected environment
        // dominates. Keep its motion on the surface.
        if (moving && bed.w>0 && bed.w<clarity && nv>.25) {
            float transfer=smoothstep(.25,.58,nv)*(1-smoothstep(.33,1,bed.w/clarity));
            objectMotion.xy=transfer*submergedMotion(hit,world+refracted*bed.w);
            // Use the apparent depth (small-angle refraction) in the
            // temporal history only. The hardware depth stays on the water.
            objectMotion.z=transfer*bed.w*.75019;
        }
    }
    float thickness=bed.a>0 ? bed.a : max(6*clarity,2*foamWidth);
    float depthRatio=thickness/clarity;
    float shallow=exp(-depthRatio);
    float3 sun=frame.sunDir.xyz;
    float3 visible=1;
    if (traced && frame.sunLight.w>0 && any(frame.sunLight.rgb>0))
        visible=waterSun(i,depth);
    float3 direct=visible*sunIrradiance(world.y)*cloudShadow(world);
    float3 fill=frame.ambient.rgb*.82;
    if(frame.airLUT.x) fill=airAmbient(n);
    float3 irradiance=fill+direct*(.36*saturate(dot(n,sun)));
    float crest=smoothstep(.21,.94,(world.y-tide.x)/max(.001,tide.y));
    float facing=pow(saturate(dot(-v,sun)),4);
    float bath=ripples(p*.024+float2(0,t*.012)).x;
    float3 body=lerp(sea[0].deep.rgb,sea[0].shallow.rgb,saturate(shallow+.27*bath*bath+.34*crest));
    float3 scatter=body*irradiance+sea[0].shallow.rgb*direct*facing*crest*.23;
    float3 transmission=exp(-float3(2.06,1.11,1.02)*depthRatio);
    float3 water=lerp(scatter,bed.rgb,bed.a>0 ? transmission : 0);
    float fresnel=.02037+.97963*fresnelWeight(nv);
    if (mirrors>0) {
        float4 hit=0;
        if (traced) hit=traceScene(world,reflected,width,cone+.002,frame.airLUT.x ? frame.lens.y : min(frame.fogWind.y,frame.lens.y));
        float3 incoming=hit.a>0 ? fogFrom(hit.rgb,reflected,hit.a,world.y) : waterSky(reflected);
        water=lerp(water,incoming,mirrors*fresnel);
        // Filter the solar lobe as the high frequencies disappear.
        float r2=lerp(.0016,.020,smoothstep(.018,.93,pixel)*saturate(variance));
        r2+=.5*solarRadius()*solarRadius();
        float toward=saturate(dot(sun,reflected));
        float sparkle=(.011/r2)*exp((toward-1)*2/r2)+.18*pow(toward,46);
        water+=direct*sparkle*mirrors;
    }
    uint3 cells=lightCells(i.clip.xy,depth);
    water+=localWater(world,v,n,body,.215,dx,dy,cells,traced);
    if (foamWidth>0 && bed.a>0) {
        // Noise breaks up the foam only where the bottom is close.
        // Integrate unresolved details to their mean at long distance.
        float band=foamWidth*(.64+.61*lerp(a.x,.5,smoothstep(.3,1.1,pixel))+.26*sin(t*1.71+p.x*.6+p.y*.32));
        float shore=1-smoothstep(0,band,thickness);
        float detail=lerp(b.x,.5,smoothstep(.12,.37,pixel))*.5+lerp(c.x,.5,smoothstep(.055,.16,pixel))*.36;
        float foam=smoothstep(0,.12,shore)*smoothstep(.4,.93,shore+detail-.31);
        water=lerp(water,sea[0].foam.rgb*irradiance,foam);
    }
    if (sea[0].style.x > 0) {
        // Treat depth and wave crests as broad paint masses. Thin ripple
        // strokes stay anchored to the sea, shrinking below a pixel with distance.
        float band = .28 * smoothstep(.31,.38,bath) + .22 * smoothstep(.58,.67,bath);
        band += .23 * smoothstep(.24,.51,crest) + .48 * shallow;
        float3 pigment = lerp(sea[0].deep.rgb, sea[0].shallow.rgb, saturate(band));
        float3 blocks = pigment * (.72*irradiance + .26*fill);
        float ripple = .60*a.x + .28*b.x + .12*c.x;
        float edge = (.50 + .21*sin(world.y*4.6 + t*.32));
        float strokes = 1-smoothstep(.007,.021 + .021*min(1,pixel),abs(ripple - edge));
        strokes *= smoothstep(.41,.64,b.x) * (1-smoothstep(.10,.48,pixel));
        float trail = smoothstep(.53,.70,ripple) * (1-smoothstep(.05,.26,pixel));
        float3 light = sea[0].foam.rgb * (.62*fill + .26*direct);
        float spangle = smoothstep(.71,.93,a.x*c.x + .27*b.x) * (1-smoothstep(.085,.23,pixel));
        float3 result = lerp(water,blocks,saturate(.64 - .55*shallow));
        result += light * (strokes * .51 + trail*.13 + spangle * 2.3);
        water = lerp(water,result,sea[0].style.x);
    }
    // A broken lip of white catches the highest crests. Below it, leave
    // the reflected sky and refracted bed visible through the returning wave.
    float lace=lerp(.5, .6*b.x+.4*c.x, 1-smoothstep(.055,.24,pixel));
    float wake=smoothstep(.003,.021,i.ripple+(.006*lace-.003));
    wake*=.32+.68*smoothstep(.23,.65,lace);
    water=lerp(water,sea[0].foam.rgb*(.79*fill+.48*direct),.72*wake);
    water = fog(clamp(water,0,128),-v,distance(frame.eyeTime.xyz,world));
    return cloudSurface(water,world,i.clip.xy);
}
float eyeZ(SeaPoint i) {
    return frame.ground.w ? lerp(frame.lens.y,frame.lens.x,i.clip.z) : dot(frame.vp[3],float4(i.world,1));
}
struct WaterOutput {
    float4 color : SV_Target0;
    float4 motion : SV_Target1;
};
WaterOutput movingWater(SeaPoint i,bool traced) {
    float z=eyeZ(i);
    WaterOutput output;
    float3 objectMotion;
    output.color=float4(oceanColor(i,z,traced,true,objectMotion),1);
    output.motion=screenMotion(i.clip,i.old,z);
    if (output.motion.z>0 && objectMotion.z>0) {
        output.motion=clamp(output.motion+objectMotion.xyzz,-65504,65504);
        output.motion.z=refractedDepth(output.motion.z);
    }
    return output;
}
[earlydepthstencil]
float4 SeaPS(SeaPoint i) : SV_Target {
    float3 ignored;
    return float4(oceanColor(i,eyeZ(i),true,false,ignored),1);
}
[earlydepthstencil]
WaterOutput SeaMotionPS(SeaPoint i) { return movingWater(i,true); }
[earlydepthstencil]
float4 SeaSkyPS(SeaPoint i) : SV_Target {
    float3 ignored;
    return float4(oceanColor(i,eyeZ(i),false,false,ignored),1);
}
[earlydepthstencil]
WaterOutput SeaSkyMotionPS(SeaPoint i) { return movingWater(i,false); }
