// Seven levels, starting at 4x4 pixels. The base is padded to a
// multiple of 64 texels so every row has an integer pitch through L6.
// The prefix sum of the preceding levels is 4/3 * (area(0)-area(i)).
uint levelIndex(uint2 base, uint level, uint2 tile) {
    uint first=base.x*base.y;
    uint offset=(first-(first>>(level*2)))*4/3;
    return offset + tile.y*(base.x>>level)+tile.x;
}
