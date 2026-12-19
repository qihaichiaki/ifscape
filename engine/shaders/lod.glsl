// Signed coverage shared by the forward and shadow passes. The same pixel
// belongs to exactly one LOD, independent of submission order and depth.
flat in float lodWeight;
float coverageThreshold(uvec2 p) {
    uint rank=0u;
    for (uint bit=0u;bit<3u;++bit) {
        uvec2 pair=(p>>bit)&uvec2(1u);
        rank=4u*rank+2u*(pair.x^pair.y)+pair.y;
    }
    return (float(rank)+.5)/64.0;
}
bool lodVisible() {
    if (lodWeight>=1.0) return true;
    float threshold=coverageThreshold(uvec2(gl_FragCoord.xy));
    return lodWeight<0.0 ? threshold>=-lodWeight : threshold<lodWeight;
}
