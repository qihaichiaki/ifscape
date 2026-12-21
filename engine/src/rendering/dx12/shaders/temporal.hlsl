#include "objects.hlsli"
#include "fullscreen.hlsli"
cbuffer Resolve : register(b1) {
    uint colorId;
    uint velocityId;
    uint historyId;
    uint signalId;
#ifdef IFSCAPE_UPSCALE
    uint rasterId;
    uint sampleCount;
#endif
};
SamplerState smoothClamp : register(s0);
// A reversible, luminance-compressed YCoCg space keeps isolated HDR
// highlights from determining the neighborhood bounds of an entire edge.
float3 encode(float3 c) {
    c = max(c, 0);
    float y = dot(c, float3(.25, .5, .25));
    return float3(y, .5 * (c.r - c.b), c.g - y) / (1 + .125 * y);
}
float3 decode(float3 c) {
    float3 linearLight = float3(c.x + c.y - c.z, c.x + c.z, c.x - c.y - c.z);
    return clamp(linearLight / max(1 - .125 * c.x, 1.0 / 17), 0, 128);
}
float3 clipBox(float3 lo, float3 hi, float3 color) {
    float3 center = (lo + hi) * .5;
    float3 delta = color - center;
    float3 d = abs(delta) / (.5 * (hi - lo) + .0001);
    return center + delta / max(1, max(d.x, max(d.y, d.z)));
}
float4 nearer(float4 a, float4 b) {
    b.z = previousDepth(b.z);
    b.w = abs(b.w);
    return b.w > 0 && (a.w == 0 || b.w < a.w) ? b : a;
}
// When an occluder moves away the background can have zero velocity.
// The four-tap coverage test alone admits history from that foreground.
float revealed(float z,float oldDepth) {
    return smoothstep(max(.006,.003*z),max(.018,.009*z),z-oldDepth);
}
float2 coord(float2 p, float2 scale) {
#ifdef IFSCAPE_UPSCALE
    return clamp(p*scale, .5*scale, 1-.5*scale);
#else
    return clamp(p, frame.raster.xy + .5, frame.raster.xy + frame.screen.xy - .5) * scale;
#endif
}
float3 tap(Texture2D<float4> history, float2 p, float2 scale) {
    return encode(history.SampleLevel(smoothClamp, coord(p, scale), 0).rgb);
}
float3 reconstruct(Texture2D<float4> history, float2 p, float2 scale) {
    float2 f = frac(p - .5);
    float2 l = -.82 * f * (1 - f) * (1 - f);
    float2 r = -.82 * f * f * (1 - f);
    float2 w = 1 - l - r;
    float2 left = 1 - f * f * (2.18 - 1.18 * f);
    float2 base = floor(p - .5) + .5;
    float2 mid = base + 1 - left / w;
    float3 c = tap(history, mid, scale) * (w.x * w.y);
    c += tap(history, float2(base.x - 1, mid.y), scale) * (l.x * w.y);
    c += tap(history, float2(base.x + 2, mid.y), scale) * (r.x * w.y);
    c += tap(history, float2(mid.x, base.y - 1), scale) * (l.y * w.x);
    c += tap(history, float2(mid.x, base.y + 2), scale) * (r.y * w.x);
    return c / (w.x + w.y - w.x * w.y);
}
// Remember *unfiltered* perceptual brightness, the last change's sign,
// its age (3 bits) and the frequency of sign changes (4 bits). This stays
// independent of the integrated RGB. A bright strand disappearing between
// samples should not force a history reset each time it reappears.
uint intensityCode(float3 hdr) {
    float y = max(0, dot(hdr, float3(.25, .5, .25)));
    return uint(round(255 * sqrt(y / (1 + y))));
}
float oscillation(int2 p, float speed, float2 range, int2 low, int2 high, inout uint2 signal) {
    if (speed >= .72) return 0;
    Texture2D<uint2> signals = ResourceDescriptorHeap[signalId];
    uint2 prior = signals[p];
    int change = int(signal.x) - int(prior.x);
    uint age = prior.y & 7;
    uint signBit = prior.y & 8;
    uint level = prior.y >> 4;
    if (abs(change) >= 7) {
        // Real flashes and animated light switches change an entire patch
        // together. Never integrate them as intermittent highlights.
        int4 neighbors = int4(signals[clamp(p + int2(-1, -1), low, high)].x,
                              signals[clamp(p + int2(1, -1), low, high)].x,
                              signals[clamp(p + int2(1, 1), low, high)].x,
                              signals[clamp(p + int2(-1, 1), low, high)].x);
        // range.x/y are encoded as Y/(1+.125*Y). Convert without decoding HDR.
        float2 limits = 255 * sqrt(range / (1 + .875 * range));
        if (all(neighbors < limits.x - 6) || all(neighbors > limits.y + 6)) return 0;
        uint side = change > 0 ? 8 : 0;
        bool reversed = signBit != side && age < 7;
        level = reversed ? min(15u, level + 10) : uint(max(0, int(level) - 2));
        signBit = side;
        age = 0;
    } else {
        age = min(7u, age + 1);
        if (age >= 5) level = uint(max(0, int(level) - 4));
    }
    signal.y = age | signBit | (level << 4);
    // Let vanished detail fade out even on a perfectly motionless background.
    return smoothstep(1, 8, float(level)) * (1 - smoothstep(2, 6, float(age))) *
           (1 - smoothstep(.05, .72, speed));
}
float4 TemporalPS(ScreenVertex input, out uint2 signal : SV_Target1) : SV_Target0 {
    Texture2D<float4> color = ResourceDescriptorHeap[colorId];
    Texture2D<float4> motion = ResourceDescriptorHeap[velocityId];
    Texture2D<float4> history = ResourceDescriptorHeap[historyId];
    uint w, h;
    history.GetDimensions(w, h);
    float2 scale = rcp(float2(w, h));
    int2 p = int2(input.pos.xy);
    int2 low = int2(frame.raster.xy), high = low + int2(frame.screen.xy) - 1;
    float4 center = motion[p];
    bool refracted = center.z < -1;
    center.z = previousDepth(center.z);
    bool fractional = center.w < 0;
    center.w = abs(center.w);
    float3 fresh = color[p].rgb;
    signal = uint2(intensityCode(fresh), 7);
    float age = frame.previousWind.w;
    if (age <= 1 || center.z < 0) return float4(fresh, center.w);
    float4 v = nearer(center, motion[clamp(p + int2(1, 0), low, high)]);
    v = nearer(v, motion[clamp(p - int2(1, 0), low, high)]);
    v = nearer(v, motion[clamp(p + int2(0, 1), low, high)]);
    v = nearer(v, motion[clamp(p - int2(0, 1), low, high)]);
    if (distance(v.xy, center.xy) > 1.5) v = center;
    float2 old = input.pos.xy + v.xy;
    if (v.z <= 0 || any(old < low) || any(old >= high + 1)) return float4(fresh, center.w);
    float4 dz = abs(history.GatherAlpha(smoothClamp, coord(old, scale)) - v.z);
    float tolerance = max(.012, .024 * v.z);
    bool matched = min(min(dz.x, dz.y), min(dz.z, dz.w)) <= tolerance;
    float3 mean = 0, square = 0, lo = 64, hi = -64, sum = 0;
    float weight = 0, peak = 0, second = 0;
    [unroll]
    for (int y = -1; y <= 1; ++y) {
        [unroll]
        for (int x = -1; x <= 1; ++x) {
            int2 cell = clamp(p + int2(x, y), low, high);
            float3 c = encode(color[cell].rgb);
            second = max(second, min(c.x, peak));
            peak = max(peak, c.x);
            mean += c;
            square += c * c;
            lo = min(lo, c);
            hi = max(hi, c);
            float2 delta = float2(x, y) - frame.raster.zw;
            float factor = exp2(-5 * dot(delta, delta));
            [branch]
            if (fractional) {
                // A binomial kernel cancels the alternating residual but
                // never borrows light from a stable or unrelated surface.
                float z = motion[cell].w;
                factor = (x == 0 ? 2 : 1) * (y == 0 ? 2 : 1);
                if (z >= 0 || abs(z + center.w) > max(.025, center.w * .025)) factor = 0;
            }
            sum += factor * c;
            weight += factor;
        }
    }
    float speed = length(v.xy);
    // Reconstruct uses several neighbours. At moving silhouettes a single
    // matching tap is insufficient evidence for *relaxing* rejection.
    float worst = max(max(dz.x, dz.y), max(dz.z, dz.w));
    float oldDepth=history[int2(old)].a;
    bool sameSurface = speed < .01 ? abs(oldDepth - v.z) <= tolerance : worst <= tolerance;
    float stable = 0;
    if (sameSurface) stable = oscillation(int2(old), speed, float2(lo.x, hi.x), low, high, signal);
    mean /= 9;
    float3 sigma = sqrt(max(0, square / 9 - mean * mean));
    float3 extent = lerp(2.2, 1.12, smoothstep(.25, 10, speed)) * sigma;
    float3 prev = reconstruct(history, old, scale);
    float3 bounded = clipBox(max(lo, mean - extent), min(hi, mean + extent), prev);
    float3 current = fractional ? sum / weight :
                     lerp(encode(fresh), sum / weight, smoothstep(0, .5, speed));
    float cap = max(.5, lerp(second, peak, .41));
    current *= min(1, cap / max(.00001, current.x));
    float mismatch = smoothstep(.38, .80, abs(current.x - bounded.x));
    bounded = lerp(bounded, current, mismatch * smoothstep(.1, .9, speed));
    float accept = matched ? 1 : .85 * (1 - smoothstep(.25, 2, speed));
    float confidence = accept * (1 - smoothstep(.035, .35, length(prev - bounded)));
    float trust = lerp(.925, .56, smoothstep(.05, .75, speed));
    bounded = lerp(bounded, prev, stable);
    confidence = lerp(confidence, 1, stable);
    trust = lerp(trust, .95, stable);
    float blend = min(1 - rcp(age), trust) * confidence;
    if (refracted) blend *= 1 - revealed(v.z,oldDepth);
    return float4(decode(lerp(current, bounded, blend)), v.w);
}
