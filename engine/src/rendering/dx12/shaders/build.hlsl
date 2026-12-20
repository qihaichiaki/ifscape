#include "objects.hlsli"
#include "vertex.hlsli"
StructuredBuffer<PlacementJob> jobs : register(t4);
RWStructuredBuffer<float3> positions : register(u0);
RWByteAddressBuffer descriptors : register(u1);

// Reuse the same morph, ground LOD, skin and wind functions as the draw.
[numthreads(64, 1, 1)]
void DeformCS(uint2 group : SV_GroupID, uint lane : SV_GroupIndex) {
    uint index = group.x + 65535 * group.y;
    if (index >= drawId) return;
    PlacementJob job = jobs[index];
    DrawData item = draws[job.drawId];
    uint vertex = job.first + lane;
    if (vertex >= item.range.z) return;
    MeshVertex v = readVertex(item, vertex);
    float4x4 transform = item.object;
    if (item.flags.z != NoOffset) transform = mul(transform, skinMatrix(item, v));
    float3 world = mul(transform, float4(v.position, 1)).xyz;
    positions[item.trace.w + vertex] = sway(world, item.properties.y, v.uv.y, frame.eyeTime.w);
}

// D3D12_RAYTRACING_INSTANCE_DESC is a row-major 3x4 followed by two
// 24/8-bit pairs and a GPU address. No frustum test: an off-camera
// object can still cast a shadow into the view.
[numthreads(64, 1, 1)]
void DescriptorsCS(uint2 group : SV_GroupID, uint lane : SV_GroupIndex) {
    uint index = group.x + 65535 * group.y;
    uint regular = (frame.counts.w + 63) / 64;
    uint id = index * 64 + lane;
    uint instance = 0;
    if (index >= regular) {
        if (index - regular >= frame.counts.y) return;
        PlacementJob job = jobs[index - regular];
        id = job.drawId;
        instance = job.first + lane;
    }
    if (id >= frame.counts.w) return;
    DrawData item = draws[id];
    if (item.trace.z == NoOffset || instance >= item.range.x) return;
    float4x4 transform = item.object;
    // Opaque surfaces remain visible in mirrors even when casting is disabled.
    uint mask = (item.flags.y & CastShadow) ? 3 : 2;
    if (item.flags.w) {
        if (index < regular) return;
        float4 tint;
        transform = mul(transform, placement(item, instance, tint));
        float3 pivot = mul(transform, float4(0, 0, 0, 1)).xyz;
        float dist = distance(pivot, frame.eyeTime.xyz);
        if (dist < item.distances.x - .5 * item.distances.z ||
            (item.distances.y > 0 && dist >= item.distances.y - .5 * item.distances.w)) mask = 0;
        transform = mul(transform, item.node);
    } else if (item.trace.w != NoOffset) {
        transform = float4x4(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1);
    }
    uint base = (item.trace.z + instance) * 64;
    descriptors.Store4(base, asuint(transform[0]));
    descriptors.Store4(base + 16, asuint(transform[1]));
    descriptors.Store4(base + 32, asuint(transform[2]));
    // DXR tests winding in object space using the left-handed convention.
    // Only deformed vertices have the object transform baked into the BLAS.
    bool reversed = item.trace.w != NoOffset && (item.flags.y & Flipped);
    uint flags = (reversed ? 2u : 0u) | ((item.flags.y & TwoSided) ? 1u : 0u)
                 | (item.properties.x > 0 ? 0u : 4u);
    descriptors.Store4(base + 48, uint4(id | (mask << 24), instance | (flags << 24), item.trace.xy));
}
