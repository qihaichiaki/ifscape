#include "scene.hlsli"
#include "fullscreen.hlsli"
ConstantBuffer<SceneData> frame : register(b0);
cbuffer Exposure : register(b1) {
    uint colorId;
    uint velocityId;
    uint tilesId;
    uint columns;
    uint rows;
    float halfExposure;
    uint maxRadius;
    uint scaled;
};
SamplerState smoothClamp : register(s0);

// xy is the radius of the symmetric exposure in display pixels, z is
// positive eye depth. Empty sky follows camera rotation, never translation.
float3 field(int2 pixel) {
    Texture2D<float4> motion = ResourceDescriptorHeap[velocityId];
    int2 low=int2(frame.raster.xy);
    int2 source=clamp(int2((pixel+.5)*frame.display.zw),0,int2(frame.screen.xy)-1);
    float4 m=motion[low+source];
    float2 d=m.z>0 ? m.xy/frame.display.zw : 0;
    if(m.w==0 && !frame.ground.w) {
        float2 ndc=(pixel+.5)/frame.display.xy*float2(2,-2)+float2(-1,1);
        float4 a=mul(frame.inverseVP,float4(ndc,1,1));
        float4 b=mul(frame.inverseVP,float4(ndc,0,1));
        float4 old=mul(frame.previousVP,float4(b.xyz*a.w-a.xyz*b.w,0));
        if(old.w>1e-6)d=(old.xy/old.w-ndc)*float2(.5,-.5)*frame.display.xy;
    }
    d*=halfExposure;
    float len=length(d);
    d*=min(1.0,float(maxRadius)/max(len,.0001));
    return float3(d,m.w==0 ? 65504 : abs(m.w));
}

RWStructuredBuffer<float4> tiles : register(u0);
groupshared uint fastest;
// Max reduction keeps the direction from one observed surface. In a tie
// choose a deterministic pixel independent of hardware wave width.
[numthreads(16,16,1)]
void TileVelocityCS(uint3 tile:SV_GroupID, uint2 xy:SV_GroupThreadID, uint i:SV_GroupIndex) {
    if(!i)fastest=0;
    GroupMemoryBarrierWithGroupSync();
    uint best=0;
    [unroll]
    for(uint k=0;k<4;++k) {
        uint2 p=xy*2+uint2(k&1,k>>1);
        int2 pixel=int2(32*tile.xy+p);
        if(all(pixel<frame.display.xy)) {
            float2 v=field(pixel).xy;
            uint packed=(uint(round(dot(v,v)*2048.0))<<10)|(p.y*32+p.x);
            best=max(best,packed);
        }
    }
    uint key=WaveActiveMax(best);
    if(WaveIsFirstLane())InterlockedMax(fastest,key);
    GroupMemoryBarrierWithGroupSync();
    if(i==0) {
        uint2 offset=uint2(fastest&31,(fastest>>5)&31);
        int2 pixel=int2(tile.xy*32+offset);
        float2 v=field(pixel).xy;
        tiles[tile.y*columns+tile.x]=float4(v,dot(v,v),0);
    }
}

float2 nearby(int2 p,float2 own) {
    StructuredBuffer<float4> maxima=ResourceDescriptorHeap[tilesId];
    int2 home=p/32;
    float3 best=float3(own,dot(own,own));
    [unroll]
    for(int j=-1;j<=1;++j) {
        [unroll]
        for(int i=-1;i<=1;++i) {
            int2 tile=home+int2(i,j);
            if(any(tile<0)||tile.x>=int(columns)||tile.y>=int(rows)) continue;
            float3 v=maxima[tile.y*columns+tile.x].xyz;
            // Reject neighboring tiles whose shutter path cannot reach us.
            float2 gap=abs(float2(p-tile*32)-15.5)-15.5;
            if(v.z>best.z && all(gap<=abs(v.xy)+.5))best=v;
        }
    }
    return best.xy;
}
float2 origin(){return scaled?float2(0,0):frame.raster.xy;}
float3 lightAt(float2 p,float2 invSize){
    Texture2D<float4> color=ResourceDescriptorHeap[colorId];
    float2 uv=(clamp(p,float2(0,0),frame.display.xy-1)+origin()+.5)*invSize;
    return color.SampleLevel(smoothClamp,uv,0).rgb;
}
// Reconstruct the centre surface with a uniform exposure. A stationary
// foreground edge must not smear onto a background moving behind it.
float3 centreField(int2 p,float3 v,float3 color,float2 invSize) {
    float radius=length(v.xy);
    if(radius<=.5)return color;
    int steps=min(16,int(ceil(radius-.5)));
    float spacing=max(1.0,radius/(steps+.5));
    float3 sum=color;
    float total=1;
    [loop]
    for(int i=1;i<=steps;++i) {
        float weight=saturate(radius/spacing-i+.5);
        [unroll]
        for(int sign=-1;sign<=1;sign+=2) {
            float2 other=p+v.xy*(i*sign*spacing/radius);
            if(any(other<-.5)||any(other>=frame.display.xy-.5))continue;
            float3 tap=field(int2(other+.5));
            float ahead=saturate((v.z-tap.z)/max(.002,tap.z*.008));
            float along=abs(dot(tap.xy,v.xy))/radius;
            float cover=saturate(along-i*spacing+.5);
            float w=weight*lerp(1,cover,ahead);
            sum+=lightAt(other,invSize)*w;
            total+=w;
        }
    }
    return sum/total;
}
// Pull a faster, nearer surface across a slower one. Use its own shutter
// radius to evaluate coverage and its depth to preserve static occluders.
float3 foreground(int2 p,float3 v,float2 guide,float3 base,float2 invSize) {
    float radius=length(guide);
    if(radius<=.5)return base;
    float2 axis=guide/radius;
    float own=abs(dot(axis,v.xy));
    if(own>=radius-.5)return base;
    int steps=min(16,int(ceil(radius-.5)));
    float spacing=max(1.0,radius/(steps+.5));
    float3 sum=0;
    float coverage=0;
    [loop]
    for(int i=1;i<=steps;++i) {
        [unroll]
        for(int sign=-1;sign<=1;sign+=2) {
            float2 other=p+axis*(i*sign*spacing);
            if(any(other<-.5)||any(other>=frame.display.xy-.5))continue;
            int2 q=int2(other+.5);
            float3 tap=field(q);
            float along=abs(dot(axis,tap.xy));
            float reach=saturate(along/spacing-i+.5);
            float ahead=saturate(1+(v.z-tap.z)/max(.002,v.z*.008));
            float pointing=abs(dot(tap.xy,float2(axis.y,-axis.x)));
            float match=saturate(1.5-pointing*i*spacing/max(along,.001));
            float weight=reach*ahead*match*saturate(along-own-.15)*spacing/max(2*along,1);
            sum+=lightAt(other,invSize)*weight;
            coverage+=weight;
        }
    }
    return (sum+base*saturate(1-coverage))/max(1,coverage);
}
float4 ShutterPS(ScreenVertex input):SV_Target {
    Texture2D<float4> color=ResourceDescriptorHeap[colorId];
    int2 p=int2(input.pos.xy-origin());
    float4 center=color[int2(input.pos.xy)];
    float3 v=field(p);
    float2 guide=nearby(p,v.xy);
    if(dot(guide,guide)<=.25)return center;
    uint w,h;
    color.GetDimensions(w,h);
    float2 invSize=rcp(float2(w,h));
    float3 base=centreField(p,v,center.rgb,invSize);
    float3 result=foreground(p,v,guide,base,invSize);
    return float4(result,center.a);
}
