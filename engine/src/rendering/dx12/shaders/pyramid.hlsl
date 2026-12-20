#include "hierarchy.hlsli"
cbuffer Pyramid : register(b1) {
    uint2 grid;
    uint2 size;
    uint2 origin;
    uint singleDepth;
    uint multiDepth;
    uint samples;
}
RWStructuredBuffer<float> chain : register(u0);
groupshared float sharedDepth[64];

// Reverse-Z: a tile only blocks a box behind its furthest covered
// sample. A single uncovered subsample keeps the whole tile open.
float pixelDepth(uint2 xy) {
    if(any(xy>=size))return 1.0;
    uint2 p=xy+origin;
    Texture2D<float> depth=ResourceDescriptorHeap[singleDepth];
    float z=depth[p];
    if(multiDepth) {
        Texture2DMS<float> coverage=ResourceDescriptorHeap[multiDepth];
        [unroll]
        for(uint j=0;j<4;++j) {
            if(j<samples)z=min(z,coverage.Load(p,j));
        }
    }
    return z;
}
void buildLevels(uint level,uint2 xy,uint lane,float farthest) {
    sharedDepth[lane]=farthest;
    GroupMemoryBarrierWithGroupSync();
    [unroll]
    for(uint k=1;k<=3;++k) {
        uint stride=1u<<(k-1);
        if(!((xy.x|xy.y)&(stride*2-1))) {
            // The four members of each reduction belong to one lane.
            float a=min(sharedDepth[lane],sharedDepth[lane+stride]);
            float b=min(sharedDepth[lane+stride*8],sharedDepth[lane+stride*9]);
            float z=min(a,b);
            sharedDepth[lane]=z;
            chain[levelIndex(grid,level+k,xy>>k)]=z;
        }
        GroupMemoryBarrierWithGroupSync();
    }
}
[numthreads(8,8,1)]
void PyramidCS(uint2 xy:SV_DispatchThreadID,uint lane:SV_GroupIndex) {
    float z=1;
    [unroll]
    for(uint i=0;i<16;++i)z=min(z,pixelDepth(xy*4+uint2(i&3,i>>2)));
    chain[levelIndex(grid,0,xy)]=z;
    buildLevels(0,xy,lane,z);
}
[numthreads(8,8,1)]
void CoarseCS(uint2 xy:SV_DispatchThreadID,uint lane:SV_GroupIndex) {
    float z=1;
    if(all(xy*32<size))z=chain[levelIndex(grid,3,xy)];
    buildLevels(3,xy,lane,z);
}
