// An all-zero target means sky or unlit. Keep the octahedron one
// quantization step away from that sentinel even at the south pole.
float2 octFold(float2 p) {
    return (1 - abs(p.yx)) * select(p >= 0, 1.0, -1.0);
}
float2 encodeNormal(float3 n) {
    n /= max(1e-12, dot(abs(n), 1));
    return .5 + (126.5/255.0) * (n.z < 0 ? octFold(n.xy) : n.xy);
}
float3 decodeNormal(float2 uv) {
    float2 p = (uv - .5) * (255.0/126.5);
    float3 n = float3(p, 1 - dot(abs(p),1));
    if (n.z < 0) n.xy = octFold(n.xy);
    return normalize(n);
}
