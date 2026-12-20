cbuffer Args : register(b1) {
    uint src, dst, width, height;
};
SamplerState linearClamp : register(s0);
[numthreads(8, 8, 1)]
void ReduceCS(uint2 p : SV_DispatchThreadID) {
    if (p.x >= width || p.y >= height) return;
    Texture2D<float4> input = ResourceDescriptorHeap[src];
    RWTexture2D<unorm float4> output = ResourceDescriptorHeap[dst];
    output[p] = input.SampleLevel(linearClamp, (p + 0.5) / uint2(width, height), 0);
}
