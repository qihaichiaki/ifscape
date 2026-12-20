#include "objects.hlsli"
#include "lighting.hlsli"
#include "fullscreen.hlsli"
#include "optics.hlsli"
#ifdef IFSCAPE_RAYS
#include "rays.hlsli"
#endif

bool clipRay(float start, float slope, inout float2 interval) {
    if (abs(slope) < 1e-7) return start >= 0;
    float t = -start / slope;
    if (slope > 0) interval.x = max(interval.x,t);
    else interval.y = min(interval.y,t);
    return interval.y > interval.x;
}
bool insideBeam(SceneLight light, float3 delta, float3 ray, inout float2 interval) {
    float3 u = light.cookieU.xyz, v = light.cookieV.xyz;
    float3 a = float3(dot(u,-delta),dot(v,-delta),dot(light.axis.xyz,-delta)*.5);
    float3 b = float3(dot(u,ray),dot(v,ray),dot(light.axis.xyz,ray)*.5);
    if (!clipRay(a.z-a.x,b.z-b.x,interval)) return false;
    if (!clipRay(a.z+a.x,b.z+b.x,interval)) return false;
    if (!clipRay(a.z-a.y,b.z-b.y,interval)) return false;
    return clipRay(a.z+a.y,b.z+b.y,interval);
}
float3 beamFilter(SceneLight lamp, float3 l, float ratio, float3 extent, float jitter, float turn, float slope) {
    if (lamp.volume.w <= 0) return 1;
    float z = max(.00001,dot(lamp.axis.xyz,-l));
    float2 uv = float2(dot(lamp.cookieU.xyz,-l),dot(lamp.cookieV.xyz,-l)) / z;
    Texture2D<float4> cookie = ResourceDescriptorHeap[NonUniformResourceIndex(uint(lamp.volume.w))];
    uint w,h;
    cookie.GetDimensions(w,h);
    float footprint = ratio*length(lamp.cookieU.xyz)*max(w,h)/z;
    // Integrate fine gel details along the projected segment, independently
    // from the much more expensive visibility samples.
    float2 delta = float2(dot(lamp.cookieU.xyz,extent),dot(lamp.cookieV.xyz,extent));
    float dz = dot(lamp.axis.xyz,extent);
    float3 total = 0;
    [unroll]
    for (uint i=0; i<6; ++i) {
        // tan(A+B) keeps even a grazing eye within the actual stratum.
        float shift = tan(((i + jitter) / 6 - .5) * turn);
        float offset = shift / max(.000001, 1 - slope * shift);
        float2 projected = (uv*z+offset*delta)/max(.00001,z+offset*dz);
        float4 c = cookie.SampleLevel(linearClamp,.5+projected,log2(max(1,footprint)));
        total += pow(max(c.rgb,0),2.2)*c.a;
    }
    return total / 6;
}
float3 scatterLight(SceneLight lamp, float3 start, float3 ray, float limit, float jitter) {
    if (lamp.volume.y <= 0) return 0;
    float3 delta = lamp.origin.xyz - start;
    float along = dot(delta,ray);
    float3 side = delta - along*ray;
    float radial2 = dot(side,side);
    float span = lamp.origin.w*lamp.origin.w - radial2;
    if (span <= 0) return 0;
    float2 interval = float2(max(0,along-sqrt(span)),min(limit,along+sqrt(span)));
    if (interval.y <= interval.x) return 0;
    bool cone = lamp.energy.w > -1;
    if (cone && !insideBeam(lamp,delta,ray,interval)) return 0;
    // Equiangular integration cancels inverse square attenuation, including
    // the 20 cm regularization used in the surface integrator.
    float radial = sqrt(radial2+.04);
    float2 angle = atan((interval-along)/radial);
    bool gel = lamp.volume.w > 0;
    uint count = gel ? 9 : (cone ? 10 : 8);
    float step = (angle.y-angle.x)/count;
    float3 sum = 0;
    float spread = 2 * frame.screen.w / max(.001,length(frame.vp[1].xyz));
    [loop]
    for (uint index=0; index<count; ++index) {
        float central = angle.x + (index + (gel ? .5 : jitter)) * step;
        float d = radial * tan(central);
        float t = d + along;
        float distance2 = radial2 + d*d;
        float inv = rsqrt(max(distance2,.00001));
        float3 l = (side - ray*d)*inv;
        float ratio = distance2/(lamp.origin.w*lamp.origin.w);
        float falloff = 1 - ratio*ratio;
        float power = falloff*falloff;
        if (cone)
            power *= smoothstep(lamp.energy.w,max(lamp.energy.w+.00001,lamp.axis.w),dot(-l,lamp.axis.xyz));
        if (power <= .000001) continue;
        float3 p = start+t*ray;
        float arc = radial + d*d/radial;
        float3 filter = beamFilter(lamp, l, spread*(frame.ground.w ? 1 : t)*inv,
                                   ray*(arc*inv), jitter, step, d/radial);
#ifdef IFSCAPE_RAYS
        if (lamp.volume.x > 0 && any(filter > 0)) {
            float dt = gel ? radial * tan(central + (jitter-.5)*step) - d : 0;
            float3 toLight = side-ray*(d+dt);
            float reach = max(.00001,length(toLight));
            filter *= visibility(p+dt*ray,toLight/reach,reach);
        }
#endif
        float phase = 1-.43*dot(l,ray);
        float trans = 1 - saturate((t-frame.fogWind.x)/(frame.fogWind.y-frame.fogWind.x));
        if (frame.airLUT.x) trans = dot(airTransmission(airPath(ray.y,t)),luma);
        if (frame.mist.x > 0) {
            float dh = (p.y-start.y)*frame.mist.z;
            float mass = abs(dh)<.001 ? 1 : (1-exp2(clamp(-dh,-30,30)))/(.693147*dh);
            float extinction = frame.mist.x*exp2(clamp((frame.mist.y-start.y)*frame.mist.z,-30,30))*mass;
            trans *= exp(-extinction*t);
        }
        sum += filter * (power*trans/(phase*phase));
    }
    return lamp.energy.rgb*lamp.volume.y*sum*(.06486*step/radial);
}
#ifdef IFSCAPE_RAYS
// Reuse the local-light volume and its bilateral upsample. Sample the
// near field more densely, where changes in visibility cover more pixels.
float3 scatterSun(float3 start, float3 ray, float limit, float jitter) {
    float3 sun = frame.sunDir.xyz;
    float forward = saturate(dot(sun,ray));
    float halo = .045 + .36 * pow(forward,4) + 1.12 * pow(forward,21);
    float reach = min(limit, 38);
    float mass = 0;
    const uint steps = 12;
    [loop]
    for (uint k = 0; k < steps; ++k) {
        float s = (k+jitter)/steps;
        float d = reach * s * (.52 + .48*s);
        float3 p = start + ray*d;
        float3 cover = visibility(p,sun,frame.traceSettings.y);
        float attenuation = exp2(-.082*d - .125*max(0,p.y-frame.mist.y));
        mass += dot(cover,luma) * (.52+.96*s) * attenuation;
    }
    float weight = reach * mass / steps;
    return sunIrradiance(start.y) * cloudShadow(start) * (weight * halo * .023 * frame.night.w);
}
#endif
float4 ScatterPS(ScreenVertex i) : SV_Target {
    Texture2D<float> depth = ResourceDescriptorHeap[post.depth];
    uint2 pixel = uint2(i.uv*frame.screen.xy + frame.raster.xy);
    float z = depth[pixel];
    float2 xy = i.uv*float2(2,-2)+float2(-1,1);
    float4 start = mul(frame.inverseVP,float4(xy,1,1));
    float4 end = mul(frame.inverseVP,float4(xy,z,1));
    float3 a = start.xyz/start.w;
    float3 segment = end.xyz/end.w - a;
    float limit = length(segment);
    float3 ray = segment/max(.00001,limit);
    float jitter = frac(52.982*frac(dot(i.pos.xy,float2(.06711056,.00583715))));
    float3 sum = 0;
#ifdef IFSCAPE_RAYS
    if (frame.night.w > 0 && frame.sunLight.w > 0 && any(frame.sunLight.rgb > 0))
        sum += scatterSun(a,ray,limit,jitter);
#endif
    uint3 cells = lightCells(pixel,frame.lens.x);
    cells.z = (frame.lightGrid.x+frame.lightGrid.y+DepthBands)*frame.lightGrid.z;
    [loop]
    for (uint word=0; word<frame.lightGrid.z; ++word) {
        uint bits = lightBits(cells,word);
        [loop]
        while (bits) {
            uint k = word*32 + firstbitlow(bits);
            bits &= bits-1;
            sum += scatterLight(lights[k],a,ray,limit,jitter);
        }
    }
    return float4(min(sum,128),logDepth(linearDepth(z)));
}
