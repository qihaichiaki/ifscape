#define IFSCAPE_TRANSPORT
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
groupshared uint nearestExit;
groupshared uint distantBacks;
float3 axisRay(uint axis) {
    float3 dir = 0;
    dir[axis >> 1] = (axis & 1) ? -1 : 1;
    return dir;
}
// Two-sided rays from the nominal grid point find the nearest
// exit from an opaque solid. A first front face means free space.
// Alpha-tested foliage and two-sided sheets do not enclose a volume.
float4 placeField(float3 p, float3 spacing, uint lane) {
    if (lane == 0) {
        nearestExit = 0xffffffffu;
        distantBacks = 0;
    }
    GroupMemoryBarrierWithGroupSync();
    if (lane < 6 && frame.counts.w) {
        RayDesc ray;
        ray.Origin = p;
        ray.Direction = axisRay(lane);
        ray.TMin = 0;
        float step = spacing[lane >> 1];
        ray.TMax = max(step,frame.traceSettings.y);
        RayQuery<RAY_FLAG_CULL_NON_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
        query.TraceRayInline(geometryScene,RAY_FLAG_NONE,2,ray);
        while (query.Proceed()) {}
        if (query.CommittedStatus() == COMMITTED_TRIANGLE_HIT && !query.CommittedTriangleFrontFace()) {
            uint flags = draws[query.CommittedInstanceID()].flags.y;
            if (!(flags & (TwoSided | Transmissive))) {
                float d = abs(query.CommittedRayT()) / step;
                if (d <= 1)
                    InterlockedMin(nearestExit,(asuint(d) & ~7u) | lane);
                else
                    InterlockedOr(distantBacks,1u << lane);
            }
        }
    }
    GroupMemoryBarrierWithGroupSync();
    // A single distant back face can be an open sheet. Only reject
    // deep probes when both signs of an axis see exits from a solid.
    if (nearestExit == 0xffffffffu)
        return (distantBacks & (distantBacks >> 1) & 0x15u) ? float4(0,0,0,1) : 0;
    float distance = asfloat(nearestExit & ~7u);
    if (distance > .42) return float4(0,0,0,1);
    return float4(axisRay(nearestExit & 7u) * spacing * min(.45, distance + .065),0);
}

[numthreads(256,1,1)]
void TransportCS(uint3 group : SV_GroupID, uint lane : SV_GroupIndex) {
    const uint index = drawId + group.x;
    const uint base = FieldStride*index;
    uint3 size = frame.fieldSize.xyz;
    uint3 cell = uint3(index%size.x,index/size.x%size.y,index/(size.x*size.y));
    // Read the previous grid in its own coordinate system. Never wrap
    // through a wall when new cells enter at the leading edge.
    int3 priorCell = int3(cell) + gridShift;
    bool retained = all(priorCell >= 0) && all(priorCell < int3(size));
    uint3 source = uint3(priorCell);
    uint oldBase = FieldStride*(source.x + size.x*(source.y + size.y*source.z));
    if (refreshPeriod > 1 && retained && (cell.x + 11*cell.y + 13*cell.z) % refreshPeriod != refreshBand) {
        ByteAddressBuffer history = ResourceDescriptorHeap[frame.fieldSize.w];
        result.Store(MomentOffset+base+4*lane,history.Load(MomentOffset+oldBase+4*lane));
        if (lane < 9) result.Store4(base+16*lane,history.Load4(oldBase+16*lane));
        return;
    }
    bool blendHistory = memory > 0 && retained;
    // Derive both ray origins and stratum indices from integer world
    // coordinates so they remain invariant when the window moves.
    int3 lattice = int3(cell) + gridOffset;
    float3 start = (liveGrid ? gridAnchor : frame.fieldOrigin.xyz) + float3(lattice)*frame.fieldSpacing.xyz;
    float4 correction = placeField(start,frame.fieldSpacing.xyz,lane);
    start += correction.xyz;
    if (blendHistory) {
        ByteAddressBuffer history = ResourceDescriptorHeap[frame.fieldSize.w];
        float4 previous = fieldPlacement(history,oldBase);
        blendHistory = previous.w == correction.w && all(abs(previous.xyz-correction.xyz) < .05*frame.fieldSpacing.xyz);
    }
    uint3 worldCell = uint3(lattice);
    uint seed = worldCell.x + size.x*(worldCell.y+size.y*worldCell.z);
    // Adjacent probes visit different strata on a live update. Offline
    // baking integrates the full direction table at the frozen tick.
    uint pattern = (phase + (seed * 2654435761u >> 24)) & phases;
    float3 sh[9] = (float3[9])0;
    float2 moments = 0;
    [loop]
    for (uint tap=0; tap<uint(frame.fieldMix.z); ++tap) {
        Tap term = taps[256*(pattern+tap)+lane];
        float4 sample;
        [branch]
        if (correction.w > 0)
            sample = 0;
        else if (frame.counts.w)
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
    uint address = base+MomentOffset+4*lane;
    if (blendHistory) {
        ByteAddressBuffer history = ResourceDescriptorHeap[frame.fieldSize.w];
        uint pair = history.Load(oldBase+MomentOffset+4*lane);
        float2 old = float2(pair&65535u,pair>>16)/65535.0;
        // Trust a newly arrived blocker immediately. Reveal lighting
        // more gradually when it moves away from the probe.
        float nearer = smoothstep(.035,.15,old.x-moments.x);
        moments = lerp(moments,old,min(memory,.74)*(1-nearer));
    }
    uint2 packed = uint2(round(65535*saturate(moments)));
    result.Store(address,packed.x|(packed.y<<16));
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
    if (lane < 9) {
        float3 value = partial[lane][0];
        float3 rate = 0;
        if (blendHistory) {
            ByteAddressBuffer history = ResourceDescriptorHeap[frame.fieldSize.w];
            float3 average = asfloat(history.Load3(oldBase));
            float3 change = partial[0][0]-average;
            // A dim blue bounce should react when the blue doorway
            // closes, even if a stronger red emitter has not changed.
            rate = change/(.001+max(partial[0][0],average));
            float3 keep = memory*(1-.98*smoothstep(.14,.42,abs(rate)));
            // The feedback solver carries a fraction of the old light
            // even without temporal filtering. When two successive
            // estimates agree on the direction of change, relax faster.
            float3 prior = asfloat(uint3(history.Load(oldBase+12),history.Load(oldBase+28),history.Load(oldBase+44)));
            float3 trend = smoothstep(.002,.025,rate*prior);
            keep *= 1-trend;
            value = lerp(value,asfloat(history.Load3(oldBase+16*lane)),keep);
            value *= 1 + trend*clamp(change/(.001+partial[0][0])*.65,-.6,.28);
        }
        // Live probes keep their three normalized slopes in SH padding.
        float meta = lane < 3 ? rate[min(2,lane)] : (lane < 7 ? correction[min(lane-3,3u)] : 0);
        result.Store4(base+16*lane,asuint(float4(value,meta)));
    }
}
