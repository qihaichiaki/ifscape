#include "objects.hlsli"
#include "vertex.hlsli"
#include "lighting.hlsli"
#include "material.hlsli"
#include "rays.hlsli"
#include "hit.hlsli"
#include "sky.hlsli"
#include "radiance.hlsli"

// Three world-space axes for each face. Row order follows cube.hpp.
StructuredBuffer<float4> axes : register(t7);
RWByteAddressBuffer capture : register(u0);
[numthreads(8,8,1)]
void CaptureCS(uint3 pixel : SV_DispatchThreadID) {
    const uint n = uint(frame.screen.x);
    if (pixel.x>=n || pixel.y>=n) return;
    float2 uv = (pixel.xy+.5)*(2.0/n)-1.0;
    uint face = pixel.z*3;
    float3 axis = axes[face].xyz + uv.x*axes[face+1].xyz + uv.y*axes[face+2].xyz;
    float3 dir = normalize(axis);
    float4 sample = 0;
    if (frame.counts.w)
        sample = traceScene(frame.eyeTime.xyz,dir,0,2.0/(n*length(axis)),frame.traceSettings.y);
    float width = 2.0/(n*length(axis));
    float3 color = sample.w>0 ? fog(sample.rgb,dir,sample.w) : skySample(dir,true,width,width);
    uint3 packed=f32tof16(clamp(color,0,65504));
    capture.Store2(8*(pixel.x+n*(pixel.y+n*pixel.z)),uint2(packed.r | (packed.g<<16), packed.b | 0x3c000000u));
}
