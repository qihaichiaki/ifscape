// Deposit and reconstruct light on the same local surface chart. The
// dominant face axis selects a projection, and the plane equation predicts
// the signed height at each grid node. Along a sloping receiver neighbouring
// triangles can therefore share light without mixing two stacked floors.
struct FluxChart {
    float3 q;
    float2 slope;
    float projected;
    uint direction, level;
};
FluxChart fluxChart(float3 p, float3 face) {
    float3 q = (p - frame.focusRegion.xyz) * (.25 * frame.photons.z / frame.focusRegion.w);
    float3 a = abs(face);
    // Break ties consistently across ray and raster normal estimates.
    float largest = max(a.x, max(a.y, a.z));
    uint k = a.x >= .999 * largest ? 0 : (a.y >= .999 * largest ? 1 : 2);
    float3 n = k == 0 ? face.yzx : (k == 1 ? face.zxy : face);
    FluxChart f;
    f.q = k == 0 ? q.yzx : (k == 1 ? q.zxy : q);
    f.slope = -n.xy / n.z;
    f.projected = abs(n.z);
    f.level = 0;
    f.direction = k * 2 + uint(n.z < 0);
    return f;
}
static const uint FluxLevels = 7;
// Disjoint chart ranges for each octave. The finest chart holds up to
// 512 cells, plus its two end nodes and a one-cell margin on either side.
static const uint FluxOffsets[FluxLevels] = {0, 265225, 332306, 349467, 353956, 355181, 355542};
FluxChart fluxLevel(FluxChart chart, uint level) {
    chart.q.xy /= float(1u << level);
    chart.slope *= float(1u << level);
    chart.level = level;
    return chart;
}
uint fluxKey(FluxChart f, int2 corner, out float height) {
    int2 cell = int2(floor(f.q.xy)) + corner;
    height = f.q.z + dot(f.slope, float2(cell) - f.q.xy);
    // Height stays at full precision for broad footprints as well. With
    // the margin, a signed normal and all levels the index fits in 32 bits.
    uint extent = 256u >> f.level;
    uint2 xy = uint2(cell + int(extent) + 1);
    uint z = uint(512 + floor(height + .5));
    uint node = FluxOffsets[f.level] + xy.y * (2 * extent + 3) + xy.x;
    return ((node * 6 + f.direction) << 10) | z;
}
uint fluxKey(FluxChart f, int2 corner) {
    float height;
    return fluxKey(f, corner, height);
}
uint fluxMaskOffset() {
    return (frame.photons.y + 1) * 16;
}
uint fluxAddress(uint key) {
    key ^= key >> 16;
    key *= 0x7feb352du;
    key ^= key >> 15;
    key *= 0x846ca68bu;
    return key ^ (key >> 16);
}
static const uint FluxAttempts = 24;
static const float FluxUnits = 16380;
float focusBlend(float3 p) {
#if defined(IFSCAPE_BASIC) || defined(IFSCAPE_SOLID)
    return 0;
#else
    if (!frame.photons.x) return 0;
    float d = distance(p, frame.focusRegion.xyz) / frame.focusRegion.w;
    return (1 - smoothstep(.82, 1, d)) * (frame.photons.w / 65535.0);
#endif
}
#ifndef IFSCAPE_EMIT
float3 fluxAt(uint key) {
    ByteAddressBuffer field = ResourceDescriptorHeap[frame.photons.x];
    uint address = fluxAddress(key);
    [loop]
    for (uint i = 0; i < FluxAttempts; ++i) {
        uint4 record = field.Load4((address & frame.photons.y) * 16);
        if (record.x == key) return float3(record.yzw);
        if (!record.x) break;
        address += i + 1;
    }
    return 0;
}
float3 nodeFlux(FluxChart chart, int2 corner) {
    float height;
    uint key = fluxKey(chart, corner, height);
    float3 light = fluxAt(key);
    // A ray/triangle hit and a rasterized point can straddle the exact
    // rounding boundary of the same plane. Collect both halves there.
    float delta = height - floor(height + .5);
    if (abs(delta) >= .49) light += fluxAt(delta < 0 ? key - 1 : key + 1);
    return light;
}
float3 focusedSun(float3 p, float3 face, float blend) {
    [branch]
    if (blend <= 0) return 0;
    ByteAddressBuffer field = ResourceDescriptorHeap[frame.photons.x];
    uint mask = field.Load(fluxMaskOffset());
    float3 light = 0;
    FluxChart base = fluxChart(p, face);
    [loop]
    while (mask) {
        FluxChart chart = fluxLevel(base, firstbitlow(mask));
        mask &= mask - 1;
        float2 f = frac(chart.q.xy);
        float3 a = lerp(nodeFlux(chart, int2(0, 0)), nodeFlux(chart, int2(1, 0)), f.x);
        float3 b = lerp(nodeFlux(chart, int2(0, 1)), nodeFlux(chart, int2(1, 1)), f.x);
        light += lerp(a, b, f.y) / float(1u << (2 * chart.level));
    }
    return light * (blend / FluxUnits) * frame.sunLight.rgb;
}
#endif
