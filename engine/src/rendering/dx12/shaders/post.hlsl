#include "objects.hlsli"
#include "exposure.hlsli"
#include "fullscreen.hlsli"
SamplerState linearClamp : register(s0);
cbuffer PostArgs : register(b1) {
    uint sourceId;
    uint first;
    uint backgroundId;
    uint meterId;
};
float3 readColor(Texture2D<float4> tex, float2 uv) {
    return tex.SampleLevel(linearClamp, uv, 0).rgb;
}
// A full-sized scene can be letterboxed. Lower levels and the display
// filter are always local to the viewport, including the edge taps.
float3 sampleLevel(Texture2D<float4> tex, float2 uv, float2 stride, float2 size) {
    if (first) uv = (clamp(uv * frame.screen.xy + stride, .5, frame.screen.xy - .5) + frame.raster.xy) / size;
    else uv += stride / size;
    float4 sample = tex.SampleLevel(linearClamp,uv,0);
    if (backgroundId) {
        Texture2D<float4> scene = ResourceDescriptorHeap[backgroundId];
        sample.rgb += (1-sample.a)*readColor(scene,uv);
    }
    return sample.rgb;
}
float4 DownPS(ScreenVertex i) : SV_Target {
    Texture2D<float4> tex = ResourceDescriptorHeap[sourceId];
    uint w, h;
    tex.GetDimensions(w, h);
    float2 size = float2(w,h);
    float3 total = sampleLevel(tex, i.uv, 0, size) * .25;
    [unroll]
    for (int a=-1; a<=1; a+=2) {
        total += sampleLevel(tex, i.uv, float2(a, 1), size) * .125;
        total += sampleLevel(tex, i.uv, float2(a,-1), size) * .125;
        total += sampleLevel(tex, i.uv, float2(2*a, 0), size) * .0625;
        total += sampleLevel(tex, i.uv, float2(0, 2*a), size) * .0625;
    }
    if (first) {
        float knee = frame.horizon.w / exposureScale(meterId);
        float peak = max(total.r, max(total.g, total.b));
        float s = .5 * knee + .0001;
        float soft = clamp(peak - knee + s, 0, 2*s);
        total *= max(soft * soft / (4*s), peak - knee) / max(.0001, peak);
    }
    return float4(total, 1);
}
float4 UpPS(ScreenVertex i) : SV_Target {
    Texture2D<float4> tex = ResourceDescriptorHeap[sourceId];
    uint w, h;
    tex.GetDimensions(w, h);
    float2 span = .75 / float2(w,h);
    float3 total = 0;
    [unroll]
    for (int y=-1; y<=1; ++y) {
        [unroll]
        for (int x=-1; x<=1; ++x) {
            float weight = (2 - abs(x)) * (2 - abs(y));
            total += readColor(tex, i.uv + float2(x,y)*span) * weight;
        }
    }
    return float4(total * (.82 / 16), 1);
}
float brightness(float3 c) {
    return dot(c, float3(.299,.587,.114));
}
float3 smoothEdges(Texture2D<float4> tex, float2 uv, float3 center) {
    float2 step = frame.screen.zw;
    float m = brightness(center);
    float a = brightness(readColor(tex, uv-step));
    float b = brightness(readColor(tex, uv+float2(step.x,-step.y)));
    float c = brightness(readColor(tex, uv+float2(-step.x,step.y)));
    float d = brightness(readColor(tex, uv+step));
    float low = min(m, min(min(a,b),min(c,d)));
    float high = max(m, max(max(a,b),max(c,d)));
    if (high-low < max(.04,.112*high)) return center;
    float2 v = float2((a+b)-(c+d),(b+d)-(a+c));
    float damp = max(.008,(a+b+c+d)*.03125);
    float2 delta = step*clamp(v/(min(abs(v.x),abs(v.y))+damp), -7, 7);
    float3 inner = .5*(readColor(tex, uv-delta/6)+readColor(tex, uv+delta/6));
    float3 outer = .5*inner+.25*(readColor(tex, uv-delta*.5)+readColor(tex, uv+delta*.5));
    float light = brightness(outer);
    return light < low || light > high ? inner : outer;
}
float4 PresentPS(ScreenVertex i) : SV_Target {
    Texture2D<float4> tex = ResourceDescriptorHeap[sourceId];
    float2 uv = i.uv;
    uint width, height;
    tex.GetDimensions(width,height);
    float2 step = rcp(float2(width,height));
    float3 c = readColor(tex, uv);
    if (frame.lens.z > 0) {
        float3 a = readColor(tex, uv+float2(step.x,0)) + readColor(tex, uv-float2(step.x,0));
        float3 b = readColor(tex, uv+float2(0,step.y)) + readColor(tex, uv-float2(0,step.y));
        c = saturate(c + frame.lens.z*clamp(c-.25*(a+b),-.12,.12));
    } else c = smoothEdges(tex, uv, c);
    return float4(c, 1);
}
