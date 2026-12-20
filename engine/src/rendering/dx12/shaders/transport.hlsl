#include "objects.hlsli"
#include "vertex.hlsli"
#include "lighting.hlsli"
#include "material.hlsli"
#include "rays.hlsli"
#include "hit.hlsli"
#include "sky.hlsli"
#include "transport.hlsli"

// A group covers one probe. Its 256 threads correspond directly to the
// distance texels. Each tap is normalized by its octahedral solid angle.
// The CPU pre-integrates the cosine convolution and removes the tiny
// quadrature residual for uniform radiance in each non-constant band.
struct Tap {
    float4 direction;
    float4 first;
    float4 second;
    float4 third;
};
StructuredBuffer<Tap> taps : register(t7);
RWByteAddressBuffer result : register(u0);
groupshared float3 partial[9][256];

[numthreads(256,1,1)]
void TransportCS(uint3 group : SV_GroupID, uint lane : SV_GroupIndex) {
    const uint index = drawId + group.x;
    const uint base = FieldStride*index;
    uint3 size = frame.fieldSize.xyz;
    uint3 cell = uint3(index%size.x,index/size.x%size.y,index/(size.x*size.y));
    float3 start = frame.fieldOrigin.xyz + cell*frame.fieldSpacing.xyz;
    float3 sh[9] = (float3[9])0;
    float2 moments = 0;
    [loop]
    for (uint tap=0; tap<uint(frame.fieldMix.z); ++tap) {
        Tap term = taps[256*tap+lane];
        float4 sample;
        [branch]
        if (frame.counts.w)
            sample = traceProbe(start,term.direction.xyz,frame.fieldMix.w);
        else
            sample = float4(skyRadiance(term.direction.xyz,false),1);
        moments += term.direction.w * sample.ww * float2(1,sample.w);
        [unroll]
        for (uint i=0;i<4;++i) {
            sh[i] += sample.rgb * term.first[i];
            sh[4+i] += sample.rgb * term.second[i];
        }
        sh[8] += sample.rgb * term.third.x;
    }
    uint2 packed = uint2(round(65535*saturate(moments)));
    result.Store(base+MomentOffset+4*lane,packed.x|(packed.y<<16));
    [unroll]
    for (uint j=0;j<9;++j) partial[j][lane] = sh[j];
    // A fixed reduction tree keeps the encoded file independent of
    // wave scheduling. One ulp in the mean can change a whole asset hash.
    [unroll]
    for (uint step=128;step>0;step>>=1) {
        GroupMemoryBarrierWithGroupSync();
        if (lane < step) {
            [unroll]
            for (uint j=0;j<9;++j) partial[j][lane] += partial[j][lane+step];
        }
    }
    GroupMemoryBarrierWithGroupSync();
    if (lane < 9) result.Store4(base+16*lane,asuint(float4(partial[lane][0],0)));
}
