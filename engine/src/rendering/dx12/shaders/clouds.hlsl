#include "objects.hlsli"
#include "lighting.hlsli"
#include "fullscreen.hlsli"
#include "sky.hlsli"

cbuffer CloudPass : register(b1) {
    uint mirrored;
};
#include "cloud_trace.hlsli"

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
    return cloudPath(eye,ray,13800,mirrored ? 2 : 1);
}
