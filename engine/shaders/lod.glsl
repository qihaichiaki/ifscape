// Signed coverage shared by the forward and shadow passes. The same pixel
// belongs to exactly one LOD, independent of submission order and depth.
flat in float lodWeight;
bool lodVisible() {
    if (lodWeight>=1.0) return true;
    uvec2 p=uvec2(gl_FragCoord.xy)&uvec2(7u);
    uint rank=0u;
    for (uint bit=0u;bit<3u;++bit) {
        uvec2 pair=(p>>bit)&uvec2(1u);
        rank=4u*rank+2u*(pair.x^pair.y)+pair.y;
    }
    float threshold=(float(rank)+.5)/64.0;
    return lodWeight<0.0 ? threshold>=-lodWeight : threshold<lodWeight;
}
