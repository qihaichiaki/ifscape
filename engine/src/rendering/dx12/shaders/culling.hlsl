#include "objects.hlsli"
#include "hierarchy.hlsli"
StructuredBuffer<PlacementJob> jobs : register(t1);
RWByteAddressBuffer commands : register(u0);
RWStructuredBuffer<uint2> instances : register(u1);

cbuffer Occlusion : register(b1) { uint2 grid; }
StructuredBuffer<float> chain : register(t2);
bool blocked(float3 center,float3 radius) {
    float4 clip=mul(frame.vp,float4(center,1));
    float4 extent=mul(abs(frame.vp),float4(radius,0));
    float nearW=clip.w-extent.w;
    if(nearW<1e-4)return false;
    float nearest=(clip.z+extent.z)/nearW;
    if(nearest>=1)return false;
    float farW=clip.w+extent.w;
    float2 a=clip.xy-extent.xy,b=clip.xy+extent.xy;
    float2 lo=min(a/nearW,a/farW);
    float2 hi=max(b/nearW,b/farW);
    float2 start=float2(lo.x,-hi.y)*.5+.5;
    float2 end=float2(hi.x,-lo.y)*.5+.5;
    // Expand a pixel to encompass subpixel snapping and coverage at
    // either extreme of a jittered, multisampled projection.
    float2 maxPixel=frame.screen.xy-1;
    uint2 first=uint2(clamp(start*frame.screen.xy+frame.raster.zw-1,0,maxPixel));
    uint2 last=uint2(clamp(end*frame.screen.xy+frame.raster.zw+1,0,maxPixel));
    uint2 span=last-first;
    uint cells=max(span.x,span.y)>>2;
    uint level=cells ? min(6u,uint(firstbithigh(cells))+1) : 0;
    first>>=level+2;
    last>>=level+2;
    if(any(last-first>1))return false;
    uint i=levelIndex(grid,level,first);
    uint x=last.x-first.x;
    uint y=(last.y-first.y)*(grid.x>>level);
    float furthest=min(min(chain[i],chain[i+x]),min(chain[i+y],chain[i+x+y]));
    return furthest>nearest+max(.000001,nearest*.0002);
}

bool inView(DrawData item, float4x4 model) {
    float3 center = mul(model, float4(item.center,1)).xyz;
    float3 radius = mul(abs((float3x3)model), item.halfBox.xyz) + item.halfBox.w;
    [unroll]
    for (uint k = 0; k < 6; ++k) {
        float4 plane = frame.planes[k];
        if (dot(plane, float4(center, 1)) + dot(abs(plane.xyz), radius) < -0.0001) return false;
    }
    if(grid.x && blocked(center,radius)) {
        commands.InterlockedAdd(16,1);
        commands.InterlockedAdd(20,item.geometry.w/3);
        return false;
    }
    return true;
}
uint commandBase(uint drawId) {
    return 24 + drawId * 40;
}
void track(uint count, uint indexCount, uint firstDraw, bool placed) {
    commands.InterlockedAdd(0, firstDraw);
    commands.InterlockedAdd(4, count);
    if (placed) commands.InterlockedAdd(8, count);
    commands.InterlockedAdd(12, count * (indexCount / 3));
}
[numthreads(64, 1, 1)]
void PrepareCS(uint2 group : SV_GroupID, uint lane : SV_GroupIndex) {
    uint id = (group.x + 65535 * group.y) * 64 + lane;
    if (id >= frame.counts.x) return;
    DrawData item = draws[id];
    uint count = 0;
    if (!item.flags.w) count = inView(item, item.object) ? 1 : 0;
    uint offset = commandBase(id);
    commands.Store4(offset, item.indexView);
    commands.Store4(offset + 16, uint4(id, item.geometry.w, count, 0));
    commands.Store2(offset + 32, 0);
    if (count) track(1, item.geometry.w, 1, false);
}
float fade(float4 band, float distanceToEye) {
    if (distanceToEye < band.x) {
        if (band.z <= 0 || distanceToEye <= band.x - band.z) return 0;
        return (distanceToEye - band.x) / band.z;
    }
    if (band.y <= 0) return 1;
    if (distanceToEye >= band.y) return 0;
    return band.w > 0 ? min(1.0, (band.y - distanceToEye) / band.w) : 1;
}
[numthreads(64, 1, 1)]
void PlaceCS(uint2 group : SV_GroupID, uint lane : SV_GroupIndex) {
    uint id = group.x + 65535 * group.y;
    if (id >= frame.counts.y) return;
    PlacementJob job = jobs[id];
    DrawData item = draws[job.drawId];
    uint index = job.first + lane;
    float weight = 0;
    if (index < item.range.x) {
        float4 tint;
        float4x4 transform = mul(item.object, placement(item, index, tint));
        float3 pivot = mul(transform, float4(0, 0, 0, 1)).xyz;
        weight = fade(item.distances, distance(pivot, frame.eyeTime.xyz));
        if (weight && !inView(item, mul(transform, item.node))) weight = 0;
    }
    // Reserve one contiguous range for all surviving lanes. Empty waves
    // perform no atomics. The index remap is consumed by the very next draw.
    bool visible = weight != 0;
    uint count = WaveActiveCountBits(visible);
    uint prefix = WavePrefixCountBits(visible);
    uint base = 0;
    if (WaveIsFirstLane() && count) {
        commands.InterlockedAdd(commandBase(job.drawId) + 24, count, base);
        track(count, item.geometry.w, base == 0, true);
    }
    base = WaveReadLaneFirst(base);
    if (visible) instances[item.range.y + base + prefix] = uint2(index, asuint(weight));
}
