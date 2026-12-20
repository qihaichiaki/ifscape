struct ScreenVertex {
    float4 pos : SV_Position;
    float2 uv : TEXCOORD0;
};
ScreenVertex ScreenVS(uint vertex : SV_VertexID) {
    ScreenVertex v;
    v.uv = float2((vertex << 1) & 2u, vertex & 2u);
    v.pos = float4(v.uv * float2(2, -2) + float2(-1, 1), 0, 1);
    return v;
}
