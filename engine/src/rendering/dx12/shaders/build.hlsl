#include "objects.hlsli"
#include "vertex.hlsli"
// In the deformation pass lo/hi are the first vertex and exclusive end.
// In the descriptor pass they hold the address of a world-space BLAS.
struct BuildJob { uint drawId, first, base, lo, hi, window; };
StructuredBuffer<BuildJob> jobs : register(t4);
RWStructuredBuffer<float3> positions : register(u0);
RWByteAddressBuffer descriptors : register(u1);

bool outsideBand(float4x4 transform, float4 band) {
    float dist = distance(mul(transform, float4(0,0,0,1)).xyz, frame.eyeTime.xyz);
    return dist < band.x - .5 * band.z || (band.y > 0 && dist >= band.y - .5 * band.w);
}

// Reuse the same morph, ground LOD, skin and wind functions as the draw.
[numthreads(64, 1, 1)]
void DeformCS(uint2 group : SV_GroupID, uint lane : SV_GroupIndex) {
    uint index = group.x + 65535 * group.y;
    if (index >= drawId) return;
    BuildJob job = jobs[index];
    uint offset = job.lo + lane;
    if (offset >= job.hi) return;
    DrawData item = draws[job.drawId];
    uint vertex = offset;
    float4x4 transform = item.object;
    if (item.flags.w) {
        uint k = offset / item.range.z;
        vertex -= k * item.range.z;
        float4 tint;
        transform = mul(transform, placement(item, job.first + k, tint));
        if (outsideBand(transform, item.distances)) {
            // DXR defines NaN X as inactive geometry. GeometryIndex still
            // identifies the original tree, also for sparse distance bands.
            positions[job.base + offset] = float3(asfloat(0x7fc00000u), 0, 0);
            return;
        }
        transform = mul(transform, item.node);
    }
    MeshVertex v = readVertex(item, vertex);
    if (item.flags.z != NoOffset) {
        float4x4 pose = skinMatrix(item, v);
        transform = item.flags.y & PoseTrace ? pose : mul(transform, pose);
    }
    float3 world = mul(transform, float4(v.position, 1)).xyz;
    positions[job.base + offset] = sway(world, item.properties.y, v.uv.y, frame.eyeTime.w);
}

// One TLAS instance per rigid placement or per world-space wind block.
// Off-camera geometry still casts shadows and appears in reflections.
[numthreads(64, 1, 1)]
void DescriptorsCS(uint2 group : SV_GroupID, uint lane : SV_GroupIndex) {
    uint index = group.x + 65535 * group.y;
    uint regular = (frame.counts.w + 63) / 64;
    uint id = index * 64 + lane;
    uint instance = 0;
    uint slot = 0;
    uint2 batch = 0;
    if (index >= regular) {
        if (index - regular >= frame.counts.y) return;
        BuildJob job = jobs[index - regular];
        if (job.base == NoOffset) return;
        uint first = job.window >> 8;
        uint count = job.window & 255u;
        if (count && lane >= first && lane < first + count) {
            if (lane != first) return;
            batch = uint2(job.lo, job.hi);
        }
        id = job.drawId;
        instance = job.first + lane;
        slot = job.base + lane;
        if (count && lane >= first + count) slot -= count - 1;
    }
    if (id >= frame.counts.w) return;
    DrawData item = draws[id];
    if (item.trace.z == NoOffset || instance >= item.range.x) return;
    if (index < regular) {
        if (item.flags.w) return;
        slot = item.trace.z;
    }
    float4x4 transform = item.object;
    uint2 address = item.trace.xy;
    // Bit 1 participates in radiance. Separate binary blockers (bit 0)
    // from transmissive filters (bit 2) for opaque early-out shadows.
    uint mask = 2;
    if (item.flags.y & CastShadow) mask |= (item.flags.y & Transmissive) ? 4 : 1;
    bool deformed = (item.trace.w != NoOffset && !(item.flags.y & PoseTrace)) || any(batch);
    if (deformed) {
        transform = float4x4(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1);
        if (any(batch)) {
            address = batch;
            instance |= WindTrace;
        }
    } else if (item.flags.w) {
        float4 tint;
        transform = mul(transform, placement(item, instance, tint));
        if (outsideBand(transform, item.distances)) mask = 0;
        transform = mul(transform, item.node);
    }
    uint base = slot * 64;
    descriptors.Store4(base, asuint(transform[0]));
    descriptors.Store4(base + 16, asuint(transform[1]));
    descriptors.Store4(base + 32, asuint(transform[2]));
    bool reversed = deformed && (item.flags.y & Flipped);
    uint flags = (reversed ? 2u : 0u) | ((item.flags.y & TwoSided) ? 1u : 0u)
                 | (item.properties.x > 0 ? 0u : 4u);
    descriptors.Store4(base + 48, uint4(id | (mask << 24), instance | (flags << 24), address));
}
