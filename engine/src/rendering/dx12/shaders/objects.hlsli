#include "scene.hlsli"
ConstantBuffer<SceneData> frame : register(b0);
StructuredBuffer<DrawData> draws : register(t0);
StructuredBuffer<FinishData> finishes : register(t8);

// Velocity.z stores previous eye depth. 0 is the sky and -1 invalidates
// history. Refracted geometry uses the remaining negative range so the
// resolve can distinguish its disocclusions from thin opaque silhouettes.
float previousDepth(float z) { return z < -1 ? -1-z : z; }
float refractedDepth(float z) { return max(-65504,-1-z); }
float4 screenMotion(float4 clip, float4 oldClip, float current) {
    if (oldClip.w <= .00001) return float4(0, 0, -1, current);
    float3 ndc = oldClip.xyz / oldClip.w;
    float2 old = (ndc.xy * float2(.5, -.5) + .5) * frame.screen.xy;
    float2 now = clip.xy - frame.raster.xy - frame.raster.zw;
    float before = frame.ground.w ? lerp(frame.lens.y, frame.lens.x, ndc.z) : oldClip.w;
    return clamp(float4(old - now, before > 0 ? before : -1, current), -65504, 65504);
}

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
