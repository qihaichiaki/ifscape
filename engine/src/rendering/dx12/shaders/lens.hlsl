#include "objects.hlsli"
#include "fullscreen.hlsli"
SamplerState linearClamp : register(s0);
#include "optics.hlsli"

struct Layers {
    float4 close : SV_Target0;
    float4 distant : SV_Target1;
};
// Reserve a tiny weight for in-focus radiance. A blurred foreground
// needs that colour behind it, a distant disc must never gather it.
static const float focused = 1.0 / 1024;
Layers SplitPS(ScreenVertex i) {
    uint2 base = 2 * uint2(i.pos.xy);
    Layers result;
    float4 front = 0, back = 0;
    float available = 0;
    [unroll]
    for (uint j = 0; j < 4; ++j) {
        uint2 at = min(base + uint2(j & 1, j >> 1), uint2(frame.screen.xy) - 1);
        float4 color = float4(radiance(at), 1);
        float coc = circle(at);
        float close = smoothstep(.4, 1.8, -coc * post.radius);
        front += color * (max(0, -coc) * close);
        back += color * ((1 - close) * (focused + max(0, coc)));
        available += 1 - close;
    }
    result.close = front * .25;
    result.distant = back / max(.001, available);
    return result;
}
float SupportPS(ScreenVertex i) : SV_Target {
    Texture2D<float4> tex = ResourceDescriptorHeap[post.foreground];
    uint2 base = uint2(i.pos.xy) * post.span;
    uint2 end = min(base + post.span, uint2(ceil(frame.screen.xy*.5)));
    float widest = 0;
    for (uint y = base.y; y < end.y; ++y)
        for (uint x = base.x; x < end.x; ++x)
            widest = max(widest, tex[uint2(x,y)].a);
    return widest;
}
float support(uint2 pixel) {
    Texture2D<float> tex = ResourceDescriptorHeap[post.support];
    uint w, h;
    tex.GetDimensions(w, h);
    int2 middle = int2(pixel / post.span);
    float widest = 0;
    [unroll]
    for (int y = -1; y <= 1; ++y) {
        [unroll]
        for (int x = -1; x <= 1; ++x)
            widest = max(widest, tex[clamp(middle+int2(x,y),0,int2(w,h)-1)]);
    }
    return widest * post.radius * .5;
}
float2 turn(float2 ray) {
    return float2(-.737368879*ray.x-.675490294*ray.y,.675490294*ray.x-.737368879*ray.y);
}
// Integrate the areas of successively wider disc shells. A nearby
// emitter contributes to pixels that are themselves in focus.
float4 closeLayer(float2 uv, float2 px, float2 ray, float reach) {
    if (reach < .225) return 0;
    Texture2D<float4> tex = ResourceDescriptorHeap[post.foreground];
    float step = (reach + .63) / 64;
    float4 total = 0;
    [loop]
    for (uint j = 0; j < 64; ++j) {
        float d = (j + .5) * step;
        float4 c = tex.SampleLevel(linearClamp, uv + px * ray * d, 0);
        float r = c.a * post.radius * .5;
        float weight = saturate(r + .5 - d) * (2 * d * step) / max(.5, r*r + .082);
        total += c * (weight / max(.001, c.a));
        ray = turn(ray);
    }
    return total / max(1, total.a);
}
float4 distantLayer(float2 uv, float2 px, float2 ray, float reach) {
    Texture2D<float4> tex = ResourceDescriptorHeap[post.background];
    float4 center = tex.SampleLevel(linearClamp, uv, 0);
    bool hole = center.a < .5 * focused;
    float scale = post.radius * .5;
    float radius = hole ? reach + .51 : scale * max(0, center.a - focused);
    float4 total = center / max(center.a, focused);
    if (radius < .45) return reach > 0 ? total : 0;
    [loop]
    for (uint j = 0; j < 56; ++j) {
        float d = radius * sqrt((j + .5) / 56);
        float4 c = tex.SampleLevel(linearClamp, uv + px * ray * d, 0);
        float extent = scale * max(0, c.a - focused);
        float weight = hole ? 1 : saturate(extent + .69 - d) * saturate(2*extent);
        total += c * (weight / max(focused, c.a));
        ray = turn(ray);
    }
    return total / max(.001, total.a);
}
Layers DiscsPS(ScreenVertex i) {
    float2 step = rcp(ceil(frame.screen.xy * .5));
    float reach = support(uint2(i.pos.xy));
    float sector = fmod(i.pos.x, 2) + 2 * fmod(i.pos.y, 2);
    float2 ray = float2(cos(1.571 * sector), sin(1.571 * sector));
    Layers result;
    result.close = closeLayer(i.uv, step, ray, reach);
    result.distant = distantLayer(i.uv, step, ray, reach);
    return result;
}
