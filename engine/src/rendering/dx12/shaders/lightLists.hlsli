// Three separable masks cost O((width + height + depth) * lights).
// No fixed per-cell light budget. Set bits preserve submission order.
uint3 lightCells(float2 pixel, float depth) {
    uint2 tile = uint2(max(pixel - frame.raster.xy, 0)) / TileSpan;
    float z = log2(max(depth, frame.lens.x) / frame.lens.x) / log2(frame.lens.y / frame.lens.x);
    uint band = min(uint(z * DepthBands), DepthBands - 1);
    uint x = frame.lightGrid.x, y = frame.lightGrid.y;
    return uint3(min(tile.x, x - 1), min(tile.y, y - 1) + x, band + x + y) * frame.lightGrid.z;
}
uint3 reflectedCells(float3 position) {
    float3 d = position - frame.eyeTime.xyz;
    uint base = frame.lightGrid.x + frame.lightGrid.y + DepthBands + 1;
    uint3 cell = uint3(worldBand(d.x), worldBand(d.y) + WorldBands, worldBand(d.z) + 2*WorldBands);
    return (base + cell) * frame.lightGrid.z;
}
uint lightBits(uint3 cells, uint word) {
    if (frame.lightGrid.w == 0) return (1u << frame.counts.z) - 1u;
    ByteAddressBuffer masks = ResourceDescriptorHeap[frame.lightGrid.w];
    uint3 address = (cells + word) * 4;
    uint2 xy = uint2(masks.Load(address.x), masks.Load(address.y));
    return xy.x & xy.y & masks.Load(address.z);
}
