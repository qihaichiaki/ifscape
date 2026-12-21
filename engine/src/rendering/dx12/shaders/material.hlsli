float4 surfaceMap(uint id, float2 uv) {
    if (id == 0) return 1;
    Texture2D<float4> tex = ResourceDescriptorHeap[NonUniformResourceIndex(id)];
    // Detail represented across the jitter sequence is a display-pixel
    // footprint. Leave the derivatives of independently traced rays alone.
    return tex.SampleGrad(tiled, uv, ddx(uv)*frame.display.z, ddy(uv)*frame.display.w);
}
float4 filteredMap(uint id, float2 uv, float2 dx, float2 dy) {
    Texture2D<float4> tex = ResourceDescriptorHeap[NonUniformResourceIndex(id)];
    return tex.SampleGrad(tiled, uv, dx, dy);
}
void readGroundGrad(DrawData item, float2 uv, float2 dx, float2 dy,
                    out float3 albedo, out float3 orm, out float3 bump) {
    Texture2D<float4> control = ResourceDescriptorHeap[NonUniformResourceIndex(item.flags.x)];
    uint w, h;
    control.GetDimensions(w, h);
    float2 at = (saturate(uv) * float2(w - 1, h - 1) + .5) / float2(w, h);
    float3 overlay = control.SampleLevel(linearClamp, at, 0).rgb;
    float4 weight = float4(saturate(1 - dot(overlay, 1.0)), overlay);
    float2 field = item.groundExtent.xy + uv * item.groundExtent.zw;
    dx *= item.groundExtent.zw;
    dy *= item.groundExtent.zw;
    albedo = orm = bump = 0;
    float total = 0;
    [unroll]
    for (uint i = 0; i < 4; ++i) {
        float f = item.groundScale[i];
        if (f == 0 || weight[i] == 0) continue;
        float2 gx = dx * (f * .4375);
        float2 gy = dy * (f * .4375);
        float rho = max(length(gx), length(gy));
        float limit = min(1.0, .5 / max(rho, .00001));
        float margin = clamp(2.0 * rho, .0625, .5);
        float2 tile = clamp(frac(field * f) * .875 + .0625, margin, 1.0 - margin);
        float2 coord = (float2(i & 1, i >> 1) + tile) * .5;
        gx *= limit;
        gy *= limit;
        float4 normalHeight = filteredMap(item.maps.z, coord, gx, gy);
        float strength = weight[i] * exp2((normalHeight.a - .5) * item.detail.w * 8);
        albedo += strength * linearColor(filteredMap(item.maps.x, coord, gx, gy).rgb);
        bump += strength * normalHeight.rgb;
        orm += strength * filteredMap(item.maps.y, coord, gx, gy).rgb;
        total += strength;
    }
    float scale = rcp(max(total, .000001));
    albedo *= scale;
    bump *= scale;
    orm *= scale;
}
void readGround(DrawData item, float2 uv, out float3 albedo, out float3 orm, out float3 bump) {
    readGroundGrad(item, uv, ddx(uv)*frame.display.z, ddy(uv)*frame.display.w, albedo, orm, bump);
}
float3 applyNormal(float3 n, float3 t, float handed, float3 bump, float scale) {
    n = normalize(n);
    if (scale == 0) return n;
    t -= n * dot(t, n);
    if (dot(t, t) < 1e-18) return n;
    t = normalize(t);
    float3 value = bump * 2.0 - 1.0;
    value.xy *= scale;
    if (dot(value, value) < 1e-12) return n;
    return normalize(t * value.x + cross(n, t) * handed * value.y + n * value.z);
}
#include "finish.hlsli"
#include "decals.hlsli"
float4 tangentFrame(Vertex i, bool front) {
    float3 t = i.tangent.xyz;
    float handed = i.tangent.w;
    if (abs(handed) < .5) {
        float2 a = ddx(i.uv), b = ddy(i.uv);
        float det = a.x * b.y - b.x * a.y;
        t = (ddx(i.world) * b.y - ddy(i.world) * a.y) * sign(det);
        // Pixel Y grows downward. Tangent charts keep their glTF handedness.
        handed = sign(det) * (front ? -1.0 : 1.0);
    }
    return float4(t,handed);
}
float threshold(uint2 p) {
    uint rank = 0;
    [unroll]
    for (uint bit = 0; bit < 3; ++bit) {
        uint2 pair = (p >> bit) & 1u;
        rank = 4u * rank + 2u * (pair.x ^ pair.y) + pair.y;
    }
    return (float(rank) + .5) / 64.0;
}
float proximityCoverage(float3 world, float fade) {
    if (fade <= 0) return 1 + fade;
    return smoothstep(.5, 1.0, distance(world, frame.eyeTime.xyz) / fade);
}
void coverage(Vertex i, DrawData item) {
    if (i.weight < 1) {
        float test = threshold(uint2(i.clip.xy));
        if (i.weight < 0 ? test < -i.weight : test >= i.weight) discard;
    }
    if (item.detail.x != 0) {
        float v = proximityCoverage(i.world, item.detail.x);
        if (v < threshold(uint2(i.clip.yx))) discard;
    }
}
struct MaterialPoint {
    float3 base, emission, n;
    float rough, metal, occlusion, alpha;
    uint decal;
    Finish finish;
};
MaterialPoint surfaceAt(Vertex i, DrawData item, bool front) {
    MaterialPoint p;
    float3 bump, orm;
    p.alpha = i.color.a;
    if (item.flags.y & Terrain) readGround(item, i.uv, p.base, orm, bump);
    else {
        float4 texel = surfaceMap(item.maps.x, i.uv);
        p.base = linearColor(texel.rgb);
        p.alpha *= texel.a;
        bump = surfaceMap(item.maps.z, i.uv).rgb;
        orm = float3(surfaceMap(item.flags.x, i.uv).r, surfaceMap(item.maps.y, i.uv).gb);
    }
    if (p.alpha < item.properties.x) discard;
    p.base *= i.color.rgb;
    float4 tangent = tangentFrame(i, front);
    p.n = applyNormal(i.normal,tangent.xyz,tangent.w,bump,item.maps.z ? item.pbr.z : 0);
    if (!front) p.n = -p.n;
    p.emission = (item.emission.rgb + i.tint.rgb * item.emission.w) * linearColor(surfaceMap(item.maps.w, i.uv).rgb);
    p.metal = saturate(item.pbr.x*orm.b);
    p.occlusion = lerp(1,orm.r,item.pbr.w);
    float rough = clamp(item.pbr.y * orm.g, .075, 1.0);
    p.decal = projectMaterial(item.flags.y >> 16,i.world,normalize(front ? i.normal : -i.normal),
                    ddx(i.world)*frame.display.z,ddy(i.world)*frame.display.w,
                    p.base,p.n,rough,p.metal,p.occlusion,p.emission);
    p.finish = finishAt(item.finish,i.uv,ddx(i.uv)*frame.display.z,ddy(i.uv)*frame.display.w,
                        i.normal,tangent,p.n,front);
    // Even a fully masked texel must participate in its quad's derivatives.
    float3 cx = ddx(p.finish.coatN), cy = ddy(p.finish.coatN);
    p.finish.rough = sqrt(min(1.0, p.finish.rough*p.finish.rough + min(.12,.18*(dot(cx,cx)+dot(cy,cy)))));
    float3 dx = ddx(p.n), dy = ddy(p.n);
    p.rough = sqrt(min(1.0, rough * rough + min(.12, .18 * (dot(dx, dx) + dot(dy, dy)))));
    return p;
}
