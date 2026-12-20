#include "objects.hlsli"
#include "lighting.hlsli"
#include "fullscreen.hlsli"
cbuffer ScreenArgs : register(b1) {
    uint hdr;
};
float hash(float3 p) {
    p = frac(p * float3(.1031, .1030, .0973));
    p += dot(p, p.yxz + 31.13);
    return frac((p.x + p.y) * p.z);
}
float dust(float3 p) {
    float n = hash(floor(p));
    float d = length(frac(p) - .5);
    return smoothstep(.978, 1.0, n) * (1.0 - smoothstep(.05, .33, d));
}
float noise(float3 p) {
    float3 u = frac(p);
    float3 i = floor(p);
    u = u * u * (3 - 2 * u);
    float2 a = lerp(float2(hash(i), hash(i + float3(0, 0, 1))),
                    float2(hash(i + float3(1, 0, 0)), hash(i + float3(1, 0, 1))), u.x);
    float2 b = lerp(float2(hash(i + float3(0, 1, 0)), hash(i + float3(0, 1, 1))),
                    float2(hash(i + float3(1, 1, 0)), hash(i + 1)), u.x);
    float2 v = lerp(a, b, u.y);
    return lerp(v.x, v.y, u.z);
}
float turbulent(float3 p) {
    return .54 * noise(p) + .28 * noise(p * 2.26 + 1.81) + .13 * noise(p * 4.16 - 3.65) +
           .05 * noise(p * 9.38);
}
float3 stellar(float3 ray) {
    float p = turbulent(ray * 6);
    float q = turbulent(ray * 23 + p);
    float h = dot(ray, float3(-.32, 1, .18)) - .16 + (p - .5) * .34 + (q - .5) * .086;
    float belt = exp(-h * h * 42);
    float knots = smoothstep(.31, .73, p * .6 + q * .4);
    float split = exp(-h * h * 392) * smoothstep(.25, .62, q);
    float3 tint = lerp(float3(.031, .14, .38), float3(.34, .082, .32), smoothstep(-.09, .09, h + q * .12));
    float sparkle = .22 * dust(604 * ray) + .35 * dust(317 * ray + .37);
    return (tint * knots + float3(.75, .81, 1) * (sparkle + .045 * knots * knots)) * belt * (1 - .83 * split);
}
float4 SkyPS(ScreenVertex v) : SV_Target {
    float2 xy = v.uv * float2(2, -2) + float2(-1, 1);
    float4 a = mul(frame.inverseVP, float4(xy, 1, 1));
    float4 b = mul(frame.inverseVP, float4(xy, 0, 1));
    float3 ray = normalize(b.xyz / b.w - a.xyz / a.w);
    float3 sky = airLight(ray);
    sky = lerp(sky, frame.ground.rgb, .84 * smoothstep(0.0, .95, -ray.y));
    if (frame.clouds.w > 0)
        sky += frame.clouds.w * (dust(ray * 199) + .53 * dust(ray * 378)) * smoothstep(.045, .3, ray.y);
    if (frame.night.y > 0) sky += frame.night.y * stellar(ray) * smoothstep(.015, .21, ray.y);
    if (frame.night.z > 0) {
        float t = frame.eyeTime.w * .064;
        float h = ray.y - .15 - (turbulent(float3(ray.xz * 3.0, t * .3)) - .4) * .3;
        float rays = noise(float3(ray.xz * 82, t)) * .3 + turbulent(float3(ray.xz * 13, t + h)) * .7;
        float3 tint = lerp(float3(.011, .95, .61), float3(.34, .08, .87), smoothstep(.025, .195, h));
        sky += frame.night.z * tint * smoothstep(.28, .78, rays) * smoothstep(-.02, .032, h) * exp(-max(0, h) * 9);
    }
    float3 delta = (ray - frame.sunDir.xyz) / max(.0001, frame.sunDir.w * .02);
    float disc = length(delta);
    if (disc < 1.04) {
        float3 body = sky + frame.sunLight.rgb * 2;
        if (frame.night.x > 0) {
            float nz = sqrt(saturate(1 - dot(delta, delta)));
            float3 p = delta - frame.sunDir.xyz * nz;
            float land = turbulent(p * 6) * .76 + noise(p * 29) * .24;
            float3 moon = (float3(.16, .29, .52) + frame.sunLight.rgb * .48) *
                (.83 + .86 * smoothstep(.38, .63, land) + .26 * noise(p * 42)) * (.69 + .31 * nz);
            body = lerp(body, moon, frame.night.x);
        }
        sky = lerp(body, sky, smoothstep(.964, 1.038, disc));
    }
    sky = environmentSky(ray, sky);
    if (frame.clouds.x > 0 && ray.y > .005) {
        float2 p = ray.xz / (ray.y + .11) * (1.4 / frame.clouds.y) -
                   frame.eyeTime.w * frame.clouds.z * float2(.018, .006);
        float cover = turbulent(float3(p, .63));
        float film = smoothstep(.45, .73, cover + (frame.clouds.x - .5) * .65) * smoothstep(.01, .24, ray.y);
        float3 shade = lerp(frame.ambient.rgb * .6, frame.horizon.rgb + .55 * frame.sunLight.rgb, 1.0 - cover);
        sky = lerp(sky, shade, film);
    }
    return float4(sky, 1);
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
float4 ResolvePS(ScreenVertex i) : SV_Target {
    Texture2D<float4> input = ResourceDescriptorHeap[hdr];
    float3 c = input.Load(int3(i.pos.xy, 0)).rgb;
    float2 pos = i.uv * 2.0 - 1;
    c *= frame.grade.x * (1 - frame.grade.z * smoothstep(.28, 1.85, dot(pos, pos)));
    c *= frame.balance.xyz;
    float l = dot(c, luma);
    c = max(0, lerp(l, c, frame.grade.w));
    if (frame.balance.w != 1) c *= pow(max(l, .0001) / .18, frame.balance.w - 1);
    c = frame.ambient.w ? filmCurve(c) : tone(c);
    c = select(c > .0031308, 1.055 * pow(max(c, 0), 1.0 / 2.4) - .055, c * 12.92);
    float dither = frac(52.982 * frac(dot(i.pos.xy, float2(.06711056, .00583715)))) - .5;
    return float4(c + dither / 255.0, 1);
}
