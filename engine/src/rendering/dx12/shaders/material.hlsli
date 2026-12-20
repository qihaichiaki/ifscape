float4 surfaceMap(uint id, float2 uv) {
    if (id == 0) return 1;
    Texture2D<float4> tex = ResourceDescriptorHeap[NonUniformResourceIndex(id)];
    return tex.Sample(tiled, uv);
}
float4 filteredMap(uint id, float2 uv, float2 dx, float2 dy) {
    Texture2D<float4> tex = ResourceDescriptorHeap[NonUniformResourceIndex(id)];
    return tex.SampleGrad(tiled, uv, dx, dy);
}
void readGround(DrawData item, float2 uv, out float3 albedo, out float3 orm, out float3 bump) {
    Texture2D<float4> control = ResourceDescriptorHeap[NonUniformResourceIndex(item.flags.x)];
    uint w, h;
    control.GetDimensions(w, h);
    float2 at = (saturate(uv) * float2(w - 1, h - 1) + .5) / float2(w, h);
    float3 overlay = control.SampleLevel(linearClamp, at, 0).rgb;
    float4 weight = float4(saturate(1 - dot(overlay, 1.0)), overlay);
    float2 field = item.groundExtent.xy + uv * item.groundExtent.zw;
    float2 dx = ddx(uv) * item.groundExtent.zw;
    float2 dy = ddy(uv) * item.groundExtent.zw;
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
float3 mappedNormal(Vertex i, float3 bump, float scale, bool front) {
    float3 n = normalize(i.normal);
    if (scale == 0) return n;
    float3 t = i.tangent.xyz;
    float handed = i.tangent.w;
    if (abs(handed) < .5) {
        float2 a = ddx(i.uv), b = ddy(i.uv);
        float det = a.x * b.y - b.x * a.y;
        t = (ddx(i.world) * b.y - ddy(i.world) * a.y) * sign(det);
        // Pixel Y grows downward. Tangent charts keep their glTF handedness.
        handed = sign(det) * (front ? -1.0 : 1.0);
    }
    t -= n * dot(t, n);
    if (dot(t, t) < 1e-18) return n;
    t = normalize(t);
    float3 value = bump * 2.0 - 1.0;
    value.xy *= scale;
    if (dot(value, value) < 1e-12) return n;
    return normalize(t * value.x + cross(n, t) * handed * value.y + n * value.z);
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
void coverage(Vertex i, DrawData item) {
    if (i.weight < 1) {
        float test = threshold(uint2(i.clip.xy));
        if (i.weight < 0 ? test < -i.weight : test >= i.weight) discard;
    }
    if (item.detail.x > 0) {
        float v = smoothstep(.5, 1.0, distance(i.world, frame.eyeTime.xyz) / item.detail.x);
        if (v < threshold(uint2(i.clip.yx))) discard;
    }
}
