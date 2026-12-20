ConstantBuffer<PostData> post : register(b1);
float linearDepth(float z) {
    if (frame.ground.w) return lerp(frame.lens.y, frame.lens.x, z);
    return frame.lens.x * frame.lens.y / lerp(frame.lens.x, frame.lens.y, z);
}
float sceneDepth(uint2 pixel) {
    uint2 p = pixel + uint2(frame.raster.xy);
    Texture2D<float> depth = ResourceDescriptorHeap[post.depth];
    float z = depth[p];
    if (post.glass) {
        Texture2D<float> glass = ResourceDescriptorHeap[post.glass];
        z = max(z, glass[p]);
    }
    return linearDepth(z);
}
float circle(uint2 pixel) {
    // Use the nearest edge of the focal interval. A zero-width interval
    // exactly recovers the signed thin-lens disc at a single focus distance.
    float depth = rcp(sceneDepth(pixel));
    float nearest = clamp(depth, post.invFocusFar, post.invFocusNear);
    return clamp(post.reach * (nearest - depth), -1, 1);
}
float logDepth(float depth) {
    return log2(1 + depth) / log2(1 + frame.lens.y);
}
float3 mediumAt(uint2 pixel) {
    Texture2D<float4> medium = ResourceDescriptorHeap[post.volume];
    Texture2D<float> depth = ResourceDescriptorHeap[post.depth];
    float z = logDepth(linearDepth(depth[pixel + uint2(frame.raster.xy)]));
    uint w, h;
    medium.GetDimensions(w, h);
    float2 center = (pixel + .5) * frame.screen.zw * float2(w,h) - .5;
    int2 start = int2(floor(center));
    float3 sum = 0;
    float norm = 0;
    [unroll]
    for (int y = -1; y <= 2; ++y) {
        [unroll]
        for (int x = -1; x <= 2; ++x) {
            int2 at = start + int2(x,y);
            float4 tap = medium[clamp(at,0,int2(w,h)-1)];
            float3 delta = float3(at-center,(tap.a-z)*94);
            float weight = exp2(-dot(delta,delta));
            sum += tap.rgb * weight;
            norm += weight;
        }
    }
    return sum / max(.001,norm);
}
float3 radiance(uint2 pixel, float2 uv) {
    Texture2D<float4> input = ResourceDescriptorHeap[post.hdr];
    float3 c;
    if (post.reconstructed) {
        Texture2D<float4> scene = ResourceDescriptorHeap[post.reconstructed];
        float4 transient = input.SampleLevel(linearClamp,uv,0);
        c = transient.rgb + (1-transient.a)*scene.SampleLevel(linearClamp,uv,0).rgb;
    } else c = input[pixel + uint2(frame.raster.xy)].rgb;
    if (post.volume) c += mediumAt(pixel);
    if (post.glow) {
        Texture2D<float4> bloom = ResourceDescriptorHeap[post.glow];
        c += frame.grade.y * bloom.SampleLevel(linearClamp, (pixel + .5) * frame.screen.zw, 0).rgb;
    }
    return c;
}
float3 radiance(uint2 pixel) {
    return radiance(pixel,(pixel+.5)*frame.screen.zw);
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
