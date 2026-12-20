#include "objects.hlsli"
StructuredBuffer<SceneLight> lights : register(t4);
RWByteAddressBuffer masks : register(u0);
groupshared uint bits[2];

bool overlap(float4 sphere, uint region) {
    uint2 dimensions = frame.lightGrid.xy;
    float4 center = float4(sphere.xyz, 1);
    float radius = sphere.w;
    if (region < dimensions.x + dimensions.y) {
        bool x = region < dimensions.x;
        float size = x ? frame.screen.x : frame.screen.y;
        float start = (x ? region : region - dimensions.x) * TileSpan;
        // One guard pixel covers projection jitter and raster quantization.
        float lo = 2.0 * (start - 1) / size - 1;
        float hi = 2.0 * (start + TileSpan + 1) / size - 1;
        float4 axis = x ? frame.vp[0] : -frame.vp[1];
        float4 a = axis - lo * frame.vp[3], b = hi * frame.vp[3] - axis;
        return dot(a, center) >= -radius * length(a.xyz) && dot(b, center) >= -radius * length(b.xyz);
    }
    uint band = region - dimensions.x - dimensions.y;
    if (band > DepthBands) {
        uint row = band - DepthBands - 1;
        uint axis = row / WorldBands;
        uint index = row % WorldBands;
        float d = sphere[axis] - frame.eyeTime[axis];
        radius += .0001 + abs(d)*.00001;
        return index >= worldBand(d-radius) && index <= worldBand(d+radius);
    }
    float ratio = frame.lens.y / frame.lens.x;
    float2 ends = frame.lens.x * pow(ratio, float2(band, band + 1) / DepthBands);
    float depth = frame.ground.w ? lerp(frame.lens.y, frame.lens.x, dot(frame.vp[2], center))
                                 : dot(frame.vp[3], center);
    float slack = .0005 + .00001 * abs(depth);
    return depth + radius + slack >= ends.x && depth - radius - slack <= ends.y;
}
[numthreads(64, 1, 1)]
void MarkLightsCS(uint2 group : SV_GroupID, uint lane : SV_GroupIndex) {
    if (lane < 2) bits[lane] = 0;
    GroupMemoryBarrierWithGroupSync();
    uint light = group.x * 64 + lane;
    if (light < frame.counts.z) {
        bool medium = group.y == frame.lightGrid.x + frame.lightGrid.y + DepthBands;
        if (medium ? lights[light].volume.y > 0 : overlap(lights[light].origin, group.y))
            InterlockedOr(bits[lane >> 5], 1u << (lane & 31));
    }
    GroupMemoryBarrierWithGroupSync();
    uint word = group.x * 2 + lane;
    if (lane < 2 && word < frame.lightGrid.z)
        masks.Store((group.y * frame.lightGrid.z + word) * 4, bits[lane]);
}
