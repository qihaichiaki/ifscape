// A tileable density/erosion field. Only the 16^3 shared seed positions
// cross the bus, once when a scene first needs weather.
StructuredBuffer<float4> centres : register(t0);
cbuffer Fill : register(b1) {
    uint outputIndex;
    uint side;
};
float4 cell(int3 grid, uint period) {
    uint3 p = asuint(grid) & (period - 1);
    return centres[p.x + p.y * 16 + p.z * 256];
}
float2 profile(float3 p, uint period) {
    p *= period;
    int3 grid = int3(p);
    float3 f = frac(p);
    float3 t = f * f * (3 - 2*f);
    float sum = 0;
    float nearest = 1;
    [unroll]
    for (int z=-1; z<=1; ++z) {
        [unroll]
        for (int y=-1; y<=1; ++y) {
            [unroll]
            for (int x=-1; x<=1; ++x) {
                int3 offset = int3(x,y,z);
                float4 seed = cell(grid+offset,period);
                float3 d = seed.xyz + offset - f;
                nearest = min(nearest, dot(d,d));
                if (x>=0 && y>=0 && z>=0) {
                    float3 weight = lerp(1-t,t,float3(offset));
                    sum += seed.w * weight.x * weight.y * weight.z;
                }
            }
        }
    }
    return float2(sum, 1-sqrt(nearest));
}
[numthreads(4,4,4)]
void CellsCS(uint3 id : SV_DispatchThreadID) {
    RWTexture3D<unorm float4> field = ResourceDescriptorHeap[outputIndex];
    float3 unit = (id+.5)/side;
    float2 a = profile(unit,4);
    float2 b = profile(unit,8);
    float2 c = profile(unit,16);
    field[id] = float4(.58*a.x+.28*b.x+.14*c.x, a.y,b.y,c.y);
}
