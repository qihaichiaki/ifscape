#include "objects.hlsli"
StructuredBuffer<PlacementJob> jobs : register(t1);
RWByteAddressBuffer commands : register(u0);
RWStructuredBuffer<uint2> instances : register(u1);

bool inView(DrawData item, float4x4 model) {
    float3 center = mul(model, float4(item.center,1)).xyz;
    float3 radius = mul(abs((float3x3)model), item.halfBox.xyz) + item.halfBox.w;
    [unroll]
    for (uint k = 0; k < 6; ++k) {
        float4 plane = frame.planes[k];
        if (dot(plane, float4(center, 1)) + dot(abs(plane.xyz), radius) < -0.0001) return false;
    }
    return true;
}
uint commandBase(uint drawId) {
    return 16 + drawId * 40;
}
void track(uint count, uint indexCount, uint firstDraw, bool placed) {
    commands.InterlockedAdd(0, firstDraw);
    commands.InterlockedAdd(4, count);
    if (placed) commands.InterlockedAdd(8, count);
    commands.InterlockedAdd(12, count * (indexCount / 3));
}
[numthreads(64, 1, 1)]
void PrepareCS(uint2 group : SV_GroupID, uint lane : SV_GroupIndex) {
    uint id = (group.x + 65535 * group.y) * 64 + lane;
    if (id >= frame.counts.x) return;
    DrawData item = draws[id];
    uint count = item.flags.w == 0 && inView(item, item.object) ? 1 : 0;
    uint offset = commandBase(id);
    commands.Store4(offset, item.indexView);
    commands.Store4(offset + 16, uint4(id, item.geometry.w, count, 0));
    commands.Store2(offset + 32, 0);
    if (count) track(1, item.geometry.w, 1, false);
}
float fade(float4 band, float distanceToEye) {
    if (distanceToEye < band.x) {
        if (band.z <= 0 || distanceToEye <= band.x - band.z) return 0;
        return (distanceToEye - band.x) / band.z;
    }
    if (band.y <= 0) return 1;
    if (distanceToEye >= band.y) return 0;
    return band.w > 0 ? min(1.0, (band.y - distanceToEye) / band.w) : 1;
}
[numthreads(64, 1, 1)]
void PlaceCS(uint2 group : SV_GroupID, uint lane : SV_GroupIndex) {
    uint id = group.x + 65535 * group.y;
    if (id >= frame.counts.y) return;
    PlacementJob job = jobs[id];
    DrawData item = draws[job.drawId];
    uint index = job.first + lane;
    float weight = 0;
    if (index < item.range.x) {
        float4 tint;
        float4x4 transform = mul(item.object, placement(item, index, tint));
        float3 pivot = mul(transform, float4(0, 0, 0, 1)).xyz;
        weight = fade(item.distances, distance(pivot, frame.eyeTime.xyz));
        if (!inView(item, mul(transform, item.node))) weight = 0;
    }
    // Reserve one contiguous range for all surviving lanes. Empty waves
    // perform no atomics. The index remap is consumed by the very next draw.
    bool visible = weight != 0;
    uint count = WaveActiveCountBits(visible);
    uint prefix = WavePrefixCountBits(visible);
    uint base = 0;
    if (WaveIsFirstLane() && count) {
        commands.InterlockedAdd(commandBase(job.drawId) + 24, count, base);
        track(count, item.geometry.w, base == 0, true);
    }
    base = WaveReadLaneFirst(base);
    if (visible) instances[item.range.y + base + prefix] = uint2(index, asuint(weight));
}
