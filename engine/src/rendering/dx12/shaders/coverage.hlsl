#include "fullscreen.hlsli"

cbuffer Samples : register(b1) {
    uint hdrSlot;
    uint depthSlot;
    uint velocitySlot;
    uint count;
};
struct Front {
    float4 color : SV_Target0;
    float depth : SV_Depth;
};
struct Moving {
    float4 color : SV_Target0;
    float4 motion : SV_Target1;
    float depth : SV_Depth;
};
// Average light before tone mapping. Depth and displacement must
// describe one real surface, even for a wire covering a single sample.
Front integrate(int2 pixel, out uint closest) {
    Texture2DMS<float4> light = ResourceDescriptorHeap[hdrSlot];
    Texture2DMS<float> z = ResourceDescriptorHeap[depthSlot];
    float3 sum = 0;
    float nearest = 0;
    closest = 0;
    [loop]
    for (uint sampleId=0; sampleId<count; ++sampleId) {
        float current = z.Load(pixel,sampleId);
        sum += light.Load(pixel,sampleId).rgb;
        closest = current > nearest ? sampleId : closest;
        nearest = max(nearest,current);
    }
    Front result;
    result.color = float4(sum / count, 1);
    result.depth = nearest;
    return result;
}
Front AveragePS(ScreenVertex i) {
    uint closest;
    return integrate(int2(i.pos.xy),closest);
}
float4 CompositePS(ScreenVertex i) : SV_Target0 {
    Texture2DMS<float4> glass = ResourceDescriptorHeap[hdrSlot];
    float4 rgba = 0;
    [loop]
    for (uint s = 0; s < count; ++s)
        rgba += glass.Load(int2(i.pos.xy), s);
    return rgba / count;
}
Moving AverageMotionPS(ScreenVertex i) {
    uint closest;
    int2 pixel = int2(i.pos.xy);
    Front front = integrate(pixel,closest);
    Texture2DMS<float4> velocity = ResourceDescriptorHeap[velocitySlot];
    Moving result;
    result.color = front.color;
    result.depth = front.depth;
    result.motion = velocity.Load(pixel,closest);
    return result;
}
