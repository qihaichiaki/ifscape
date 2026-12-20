ConstantBuffer<PostData> post : register(b1);
float sceneDepth(uint2 pixel) {
    uint2 p = pixel + uint2(frame.raster.xy);
    Texture2D<float> depth = ResourceDescriptorHeap[post.depth];
    float z = depth[p];
    if (post.glass) {
        Texture2D<float> glass = ResourceDescriptorHeap[post.glass];
        z = max(z, glass[p]);
    }
    if (frame.ground.w) return lerp(frame.lens.y, frame.lens.x, z);
    return frame.lens.x * frame.lens.y / lerp(frame.lens.x, frame.lens.y, z);
}
float circle(uint2 pixel) {
    return clamp(post.reach * (post.invFocus - rcp(sceneDepth(pixel))), -1, 1);
}
float3 radiance(uint2 pixel) {
    Texture2D<float4> input = ResourceDescriptorHeap[post.hdr];
    float3 c = input[pixel + uint2(frame.raster.xy)].rgb;
    if (post.glow) {
        Texture2D<float4> bloom = ResourceDescriptorHeap[post.glow];
        c += frame.grade.y * bloom.SampleLevel(linearClamp, (pixel + .5) * frame.screen.zw, 0).rgb;
    }
    return c;
}
float4 reconstructLayer(uint slot, float2 pixel) {
    Texture2D<float4> tex = ResourceDescriptorHeap[slot];
    float2 step = .5 / ceil(frame.screen.xy * .5);
    float2 uv = pixel * step;
    float4 total = tex.SampleLevel(linearClamp, uv+step, 0) + tex.SampleLevel(linearClamp, uv-step, 0);
    total += tex.SampleLevel(linearClamp, uv + float2(step.x,-step.y), 0);
    total += tex.SampleLevel(linearClamp, uv + float2(-step.x,step.y), 0);
    return .25 * total;
}
