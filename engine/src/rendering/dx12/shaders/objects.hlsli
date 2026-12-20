#include "scene.hlsli"
ConstantBuffer<SceneData> frame : register(b0);
StructuredBuffer<DrawData> draws : register(t0);

// Monotone, eye-relative partition with infinite outer cells. A light
// floods a range of bands on each axis, including both end points.
uint worldBand(float d) {
    float focus = max(1.0, .25 * frame.reflection.y);
    float coordinate = (.5 * WorldBands) * (1 + d / (focus + abs(d)));
    return min(WorldBands-1, uint(max(0,coordinate)));
}

float4x4 placement(DrawData item, uint index, out float4 tint) {
    ByteAddressBuffer stream = ResourceDescriptorHeap[NonUniformResourceIndex(item.flags.w)];
    uint start = index * 64;
    tint = asfloat(stream.Load4(start + 48));
    return float4x4(asfloat(stream.Load4(start)), asfloat(stream.Load4(start + 16)),
                    asfloat(stream.Load4(start + 32)), float4(0, 0, 0, 1));
}
