#include "objects.hlsli"
#include "lighting.hlsli"
#include "fullscreen.hlsli"
#include "sky.hlsli"

cbuffer CloudPass : register(b1) {
    uint mirrored;
    uint steps;
};
float3 airPoint(float3 p) {
    return (p - frame.eyeTime.w*frame.clouds.z*float3(8.7,0,2.3))/frame.clouds.y;
}
float4 vapour(float3 p) {
    Texture3D<float4> field = ResourceDescriptorHeap[frame.weather.x];
    return field.SampleLevel(tiled,p,0);
}
// Heights in metres after weather scaling. Empty columns and light
// samples avoid evaluating the two fine erosion frequencies.
float density(float3 p, bool detail) {
    float h = (p.y-460)/920;
    if (h <= 0 || h >= 1) return 0;
    float wet = vapour(float3(p.x*.00019,.135,p.z*.00019)).r;
    float cap = clamp(.57+2.32*(wet-.43),.16,1);
    float body = smoothstep(0,.125,h)*(1-smoothstep(.24*cap,cap,h));
    if (body < .001) return 0;
    float3 q = (p + float3(122*h,0,26*h))*float3(.00041,.00022,.00041);
    float4 layer = vapour(q);
    float billow = dot(layer.gba,float3(.53,.31,.16));
    float volume = .67*wet + .33*layer.r + (frame.clouds.x-.55)*.63;
    volume += (billow-.53)*.35 - (1-body)*.34 - .425;
    if (volume <= 0) return 0;
    if (detail) {
        float t = frame.eyeTime.w * frame.clouds.z;
        float4 edge = vapour(q*4.87+float3(0,.24,t*.005));
        float erosion = 1-dot(edge.gba,float3(.54,.29,.17));
        volume -= erosion*.128;
        volume += (vapour(q*13.3).g-.53)*.046;
    } else {
        volume -= .045;
    }
    return saturate(volume * 7.4);
}
float ShadowCloudPS(ScreenVertex i) : SV_Target {
    float3 sun = frame.sunDir.xyz;
    float2 xz = frame.cloudMap.xy + frame.cloudMap.z*(i.uv*2-1);
    float3 p = airPoint(float3(xz.x,0,xz.y));
    float3 ray = sun/max(sun.y,.065);
    float ds = 920.0/20;
    float mass = 0;
    [loop]
    for (uint j=0; j<20 && mass<12; ++j)
        mass += density(p + ray*(460+(j+.5)*ds),false);
    return (1-exp(-mass*ds*.0049/max(.28,sun.y)))*smoothstep(.023,.105,sun.y);
}
float optical(float3 p, float3 sun) {
    float mass = .55*density(p + 37*sun,false);
    mass += 1.13*density(p + 96*sun,false);
    mass += 1.56*density(p + 219*sun,false);
    mass += 2.18*density(p + 443*sun,false);
    mass += 2.62*density(p + 738*sun,false);
    return mass;
}
float4 CloudPS(ScreenVertex i) : SV_Target {
    float2 xy = i.uv*float2(2,-2)+float2(-1,1);
    if (mirrored) xy *= mirrorPad;
    float4 a = mul(frame.inverseVP,float4(xy,1,1));
    float4 b = mul(frame.inverseVP,float4(xy,0,1));
    float3 ray = normalize(b.xyz/b.w-a.xyz/a.w);
    float3 eye = frame.eyeTime.xyz;
    if (mirrored) {
        ray.y = -ray.y;
        eye.y = 2*frame.cloudMap.w-eye.y;
    }
    float3 origin = airPoint(eye);
    float slope = abs(ray.y) < .00001 ? .00001 : ray.y;
    float2 bounds = (float2(460,1380)-origin.y)/slope;
    float enter = max(0,min(bounds.x,bounds.y));
    float leave = min(13800,max(bounds.x,bounds.y));
    if (enter >= leave) return 0;
    uint count = (uint)ceil(steps*clamp((leave-enter)/3400,.52,1.62));
    float ds = (leave-enter)/count;
    float noiseValue = frac(52.982*frac(dot(i.pos.xy,float2(.06711056,.00583715))));
    float start = enter + ds*lerp(.5,noiseValue,.68);
    float3 sun = frame.sunDir.xyz;
    float angle = saturate(dot(ray,sun));
    float silver = .41*pow(angle,26) + 1.14*pow(angle,170);
    float3 air = airLight(ray);
    float3 lowSun = sunIrradiance(475*frame.clouds.y);
    float3 highSun = sunIrradiance(1230*frame.clouds.y);
    float3 lowFill = frame.ambient.rgb*.31+frame.horizon.rgb*.11+frame.sky.rgb*.18;
    float3 highFill = frame.ambient.rgb*.89+frame.sky.rgb*.25;
    if (frame.airLUT.x) {
        lowFill = airAmbient(float3(0,-1,0))*.65;
        highFill = airAmbient(float3(0,1,0));
    }
    float trans = 1;
    float3 radiance = 0;
    [loop]
    for (uint j=0; j<count && trans>.008; ++j) {
        float d = start + ds*j;
        float3 p = origin + d*ray;
        float rho = density(p,true);
        if (rho<.002) continue;
        float h = smoothstep(475,1230,p.y);
        float mass = optical(p,sun);
        float3 indirect = lerp(lowFill,highFill,h);
        // Approximate further scattering orders with wider phase
        // functions and progressively less effective extinction.
        float primary = (.31+silver)*exp(-mass*1.44);
        float bounce = (.102+.068*angle)*exp(-mass*.43) + .021*exp(-mass*.12);
        float3 direct = lerp(lowSun,highSun,h) * (primary + bounce);
        float3 lit = indirect + direct*(1+.44*(1-rho)*(1-rho));
        float mist = 1-exp(-d*.000044*frame.sky.w);
        float weight = 1-exp(-rho*ds*.017);
        if (frame.airLUT.x) lit = airPerspective(lit,ray,d*frame.clouds.y);
        else lit = lerp(lit,air,mist);
        radiance += trans*weight*lit;
        trans *= 1-weight;
    }
    float fade = 1-smoothstep(5200,13700,enter);
    return float4(radiance,1-trans)*fade;
}
