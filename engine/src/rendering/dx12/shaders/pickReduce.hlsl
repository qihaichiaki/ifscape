// Eight words (slot, reverse depth, entity, inclusive LTRB, face) followed by
// optional per-entity counts. Do not send a framebuffer back for a click.
StructuredBuffer<uint> owners : register(t0);
RWByteAddressBuffer result : register(u0);
cbuffer Args : register(b1) {
    uint2 origin, extent;
    uint2 lower, upper;
    uint sheet;
    uint2 pointInTile;
    uint depthSheet;
};
uint entity(uint key) {
    if (key & 0x80000000u) return key & 0xffffffu;
    return owners[key];
}

[numthreads(1, 1, 1)]
void PickPointCS() {
    Texture2D<uint2> image = ResourceDescriptorHeap[sheet];
    Texture2D<float> depth = ResourceDescriptorHeap[depthSheet];
    uint2 hit = image[pointInTile];
    float z = hit.x && !(hit.x & 0x80000000u) ? depth[pointInTile] : 0;
    result.Store3(0, uint3(hit.x, asuint(z), entity(hit.x)));
    result.Store(28, hit.y);
}

[numthreads(8, 8, 1)]
void PickBoundsCS(uint2 pixel : SV_DispatchThreadID) {
    if (any(pixel >= extent)) return;
    Texture2D<uint2> image = ResourceDescriptorHeap[sheet];
    uint id = entity(image[pixel].x);
    if (!id) return;
    uint2 p = origin + pixel;
    if (id == result.Load(8)) {
        uint2 lo = WaveActiveMin(p);
        uint2 hi = WaveActiveMax(p);
        if (WaveIsFirstLane()) {
            result.InterlockedMin(12, lo.x);
            result.InterlockedMin(16, lo.y);
            result.InterlockedMax(20, hi.x);
            result.InterlockedMax(24, hi.y);
        }
    }
    if (all(p >= lower) && all(p < upper)) {
        // Large uninterrupted surfaces take a single atomic per wave.
        bool same = WaveActiveAllEqual(id);
        uint count = same ? WaveActiveCountBits(true) : 1;
        if (!same || WaveIsFirstLane()) result.InterlockedAdd(32 + 4 * id, count);
    }
}
