#include "objects.hlsli"
#include "hierarchy.hlsli"
StructuredBuffer<PlacementJob> jobs : register(t1);
RWByteAddressBuffer commands : register(u0);
RWStructuredBuffer<uint2> instances : register(u1);

cbuffer Occlusion : register(b1) { uint2 grid; uint jobCount; float pixelLimit; uint commandLimit; }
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

bool visibleBox(float3 center,float3 radius,uint indexCount) {
    [unroll]
    for (uint k = 0; k < 6; ++k) {
        float4 plane = frame.planes[k];
        if (dot(plane, float4(center, 1)) + dot(abs(plane.xyz), radius) < -0.0001) return false;
    }
    if(grid.x && blocked(center,radius)) {
        commands.InterlockedAdd(16,1);
        commands.InterlockedAdd(20,indexCount/3);
        return false;
    }
    return true;
}
bool inView(DrawData item, float4x4 model) {
    float3 center = mul(model, float4(item.center,1)).xyz;
    float3 radius = mul(abs((float3x3)model), item.halfBox.xyz) + item.halfBox.w;
    return visibleBox(center,radius,item.geometry.w);
}
uint commandBase(uint drawId) {
    return 32 + drawId * 44;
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
    if (!item.flags.w && !(item.flags.y & Clustered)) count = inView(item, item.object) ? 1 : 0;
    uint offset = commandBase(id);
    commands.Store4(offset, item.indexView);
    commands.Store4(offset + 16, uint4(id, 0, item.geometry.w, count));
    commands.Store3(offset + 32, 0);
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
        commands.InterlockedAdd(commandBase(job.drawId) + 28, count, base);
        track(count, item.geometry.w, base == 0, true);
    }
    base = WaveReadLaneFirst(base);
    if (visible) instances[item.range.y + base + prefix] = uint2(index, asuint(weight));
}

// The original triangle list remains in the same page. Each cluster
// addresses a contiguous range of the additional, decoded index data.
// Header, group and cluster records are all 32 bytes (cluster_layout.hpp).
StructuredBuffer<ClusterJob> clusterJobs : register(t3);
bool needsDetail(ByteAddressBuffer raw,uint groups,uint id,float4x4 model,float stretch,float scale) {
    uint address=groups+32*id;
    float4 sphere=asfloat(raw.Load4(address));
    float error=asfloat(raw.Load(address+16));
    if(error>=1e30)return true;
    float3 center=mul(model,float4(sphere.xyz,1)).xyz;
    float d=frame.ground.w ? 1.0 : max(frame.lens.x,distance(center,frame.eyeTime.xyz)-sphere.w*stretch);
    return error*scale>d*pixelLimit;
}

[numthreads(64,1,1)]
void SelectClustersCS(uint2 group:SV_GroupID,uint lane:SV_GroupIndex) {
    uint id=group.x+65535*group.y;
    if(id>=jobCount)return;
    ClusterJob job=clusterJobs[id];
    DrawData item=draws[job.drawId];
    ByteAddressBuffer raw=ResourceDescriptorHeap[item.geometry.x];
    uint2 count=raw.Load2(job.base+12);
    uint cid=job.first+lane;
    if(cid>=count.y)return;
    uint groups=job.base+32;
    uint pieces=groups+32*count.x;
    uint indices=pieces+32*count.y;
    uint off=pieces+32*cid;
    uint4 part=raw.Load4(off+16);
    float scale=job.stretch*(.5*frame.display.y*length(frame.vp[1].xyz));
    // Test both ends of the refinement dependency, using the very same
    // group bounds on either side. Testing a cluster's own sphere here
    // would let adjacent levels make contradictory choices at a seam.
    if(!needsDetail(raw,groups,part.x,item.object,job.stretch,scale))return;
    if(part.y!=NoOffset && needsDetail(raw,groups,part.y,item.object,job.stretch,scale))return;
    float4 bound=asfloat(raw.Load4(off));
    float3 center=mul(item.object,float4(bound.xyz,1)).xyz;
    if(!visibleBox(center,(bound.w*job.stretch).xxx,part.w))return;
    // Join consecutive, visible index spans with the same surface error.
    // Only merge after checking actual offsets. Hardware lane order need
    // not agree with SV_GroupIndex, and culled lanes can split any span.
    uint nextLane = WaveGetLaneIndex() + 1;
    uint4 active = WaveActiveBallot(true);
    bool hasNext = nextLane < WaveGetLaneCount() && (active[(nextLane >> 5) & 3] & (1u << (nextLane & 31))) != 0;
    uint2 next = WaveReadLaneAt(part.yz, hasNext ? nextLane : WaveGetLaneIndex());
    bool endRun = !hasNext || next.x != part.y || next.y != part.z + part.w;
    uint runId = WavePrefixCountBits(endRun);
    uint preceding = WaveMultiPrefixSum(part.w, WaveMatch(runId));
    if (!endRun) return;
    part.z -= preceding;
    part.w += preceding;
    // Only accepted clusters append a command. Count and arguments share
    // one buffer, so no CPU round trip is needed for ExecuteIndirect.
    uint amount=WaveActiveCountBits(true);
    uint total=WaveActiveSum(part.w/3);
    uint first=0;
    if(WaveIsFirstLane()) {
        uint prior;
        commands.InterlockedOr(commandBase(job.drawId)+40,1,prior);
        commands.InterlockedAdd(24,amount,first);
        commands.InterlockedAdd(28,total);
        commands.InterlockedAdd(0,amount);
        commands.InterlockedAdd(4,1-prior);
        commands.InterlockedAdd(12,total);
    }
    uint slot=WaveReadLaneFirst(first)+WavePrefixCountBits(true);
    if(slot>=commandLimit)return;
    uint output=commandBase(frame.counts.x+slot);
    uint start=(indices-item.geometry.z)/4+part.z;
    commands.Store4(output,item.indexView);
    float deviation = part.y==NoOffset ? 0 : asfloat(raw.Load(groups+32*part.y+16));
    commands.Store4(output+16,uint4(job.drawId,asuint(deviation),part.w,1));
    commands.Store3(output+32,uint3(start,0,0));
}
