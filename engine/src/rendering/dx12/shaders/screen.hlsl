#include "objects.hlsli"
#include "exposure.hlsli"
#include "lighting.hlsli"
#include "fullscreen.hlsli"
#include "optics.hlsli"
#include "sky.hlsli"
float4 SkyPS(ScreenVertex v) : SV_Target {
    float2 xy = v.uv * float2(2, -2) + float2(-1, 1);
    float4 a = mul(frame.inverseVP, float4(xy, 1, 1));
    float4 b = mul(frame.inverseVP, float4(xy, 0, 1));
    float3 ray = normalize(b.xyz / b.w - a.xyz / a.w);
    float footprint = max(length(ddx(ray)),length(ddy(ray)));
    return float4(cloudLayer(skySample(ray,true,footprint,fwidth(ray.y)),frame.weather.y,v.uv,1),1);
}
float3 filmCurve(float3 value) {
    float3 x = lerp(value, dot(value, luma), .20);
    float3 scaled = min(x, 65504.0) / .18;
    float3 y = scaled * sqrt(scaled);
    y = y / (y + .82 / .18);
    float shoulder = smoothstep(.45, 4.0, max(value.r, max(value.g, value.b)));
    return saturate(lerp(dot(y, luma), y, 1.25 - .20 * shoulder));
}
float3 tone(float3 x) {
    float peak = max(x.r, max(x.g, x.b));
    const float start = .63;
    if (peak <= start) return x;
    float h = peak - start;
    float mapped = start + h * (1.0 - start) / (1.0 - start + h);
    return lerp(x * (mapped / peak), mapped, h / (h + 4.0));
}
float3 lookColor(float3 c) {
    Texture3D<float4> lut = ResourceDescriptorHeap[uint(frame.lookScale.w)];
    uint w, h, d;
    lut.GetDimensions(w,h,d);
    uint3 end = uint3(w,h,d) - 1;
    float3 p = saturate((c - frame.lookLow.xyz) * frame.lookScale.xyz) * end;
    uint3 base = min(uint3(p), end - 1);
    float3 f = p - base;
    uint3 a = uint3(1,0,0), b = uint3(0,1,0), z = uint3(0,0,1), t;
    if (f.x < f.y) { f.xy=f.yx; t=a; a=b; b=t; }
    if (f.y < f.z) { f.yz=f.zy; t=b; b=z; z=t; }
    if (f.x < f.y) { f.xy=f.yx; t=a; a=b; b=t; }
    float3 value = lut[base].rgb * (1-f.x) + lut[base+a].rgb * (f.x-f.y)
                 + lut[base+a+b].rgb * (f.y-f.z) + lut[base+1].rgb * f.z;
    return lerp(c,value,abs(frame.lookLow.w));
}
float4 ResolvePS(ScreenVertex i) : SV_Target {
    float2 pixel = i.uv * frame.screen.xy;
    float3 c = radiance(uint2(pixel),i.uv);
    if (post.radius > 0) {
        float angle = abs(circle(uint2(pixel))) * post.radius;
        float4 foreground = reconstructLayer(post.foreground, pixel);
        float4 background = reconstructLayer(post.background, pixel);
        float covered = smoothstep(.01,.12,background.a)*smoothstep(.56,2.68,angle);
        c = lerp(c, background.rgb/max(.001,background.a),covered);
        c = c * (1 - foreground.a) + foreground.rgb;
    }
    float2 pos = i.uv * 2.0 - 1;
    c *= exposureScale(post.meter) * (1 - frame.grade.z * smoothstep(.28, 1.85, dot(pos, pos)));
    c *= frame.balance.xyz;
    float l = dot(c, luma);
    c = max(0, lerp(l, c, frame.grade.w));
    if (frame.balance.w != 1) c *= pow(max(l, .0001) / .18, frame.balance.w - 1);
    if (frame.lookLow.w < 0) c = max(0, lookColor(c));
    c = frame.ambient.w ? filmCurve(c) : tone(c);
    c = select(c > .0031308, 1.055 * pow(max(c, 0), 1.0 / 2.4) - .055, c * 12.92);
    if (frame.lookLow.w > 0) c = lookColor(c);
    float dither = frac(52.982 * frac(dot(pixel, float2(.06711056, .00583715)))) - .5;
    return float4(c + dither / 255.0, 1);
}
