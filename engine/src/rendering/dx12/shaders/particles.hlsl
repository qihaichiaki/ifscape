#include "objects.hlsli"
#include "lighting.hlsli"
#include "particle_data.hlsli"

StructuredBuffer<ParticleLayer> layers : register(t5);
StructuredBuffer<Billboard> immediate : register(t7);
RWStructuredBuffer<uint2> keys : register(u0);
RWStructuredBuffer<uint2> ordered : register(u1);
RWStructuredBuffer<Billboard> outputSprites : register(u2);
RWByteAddressBuffer scratch : register(u3);

cbuffer Particles : register(b1) {
    uint total, cpuCount, layerCount, groups;
    float4 cameraForward;
    uint shift;
};

// A birth's identity is independent of frame rate, its current position in
// the stream and any earlier culling. Integer permutation based on PCG,
// Jarzynski & Olano, https://jcgt.org/published/0009/03/02/ .
float4 samples4(uint id,uint seed,uint channel) {
    uint4 a = uint4(id,seed,channel,0x9e3779b9u);
    a = a * 1664525u + 1013904223u;
    a.x += a.y*a.w;
    a.y += a.z*a.x;
    a.z += a.x*a.y;
    a.w += a.y*a.z;
    a ^= a >> 16;
    a.x += a.y*a.w;
    a.y += a.z*a.x;
    a.z += a.x*a.y;
    a.w += a.y*a.z;
    return float4(a >> 8) * (1.0/16777216.0);
}

// Integrate dv/dt = acceleration - drag*v. Use the series near zero to
// avoid losing the acceleration term at low drag or near a fresh birth.
void ballistic(float t,float drag,float3 v0,float3 a,out float3 position,out float3 velocity) {
    float x = drag*t;
    float decay = exp(-x);
    float u,w;
    if (x < .04) {
        u = t * (1 + x*(-.5 + x*(1.0/6.0 - x/24.0)));
        w = t*t * (.5 + x*(-1.0/6.0 + x*(1.0/24.0 - x/120.0)));
    } else {
        u = (1-decay)/drag;
        w = (t-u)/drag;
    }
    position = v0*u + a*w;
    velocity = v0*decay + a*u;
}
Billboard makeSprite(uint slot) {
    uint lo=0, hi=layerCount;
    [loop] while (hi-lo>1) {
        uint mid=(lo+hi)>>1;
        if (layers[mid].range.x>slot) hi=mid; else lo=mid;
    }
    ParticleLayer s=layers[lo];
    uint local=slot-s.range.x;
    bool burst=local<s.range.y;
    uint index=local-s.range.y;
    uint birth=burst ? local : s.range.z-index;
    uint seed=s.range.w ^ (burst ? 0x23575d2fu : 0);
    float t=burst ? s.time.w : s.time.x+float(index)*s.time.y;
    float4 r=samples4(birth,seed,1);
    float life=s.time.z*(1-r.w*s.size.w);
    Billboard b=(Billboard)0;
    if (t>=life) return b;
    float age=saturate(t/life);
    float4 amount=samples4(birth,seed,2);
    float diameter=lerp(s.size.x,s.size.y,age)*(1+s.size.z*(2*amount.w-1))*s.sway.w;
    float4 tint=lerp(s.color,s.endColor,age);
    if(s.fade.x>0) tint.a*=smoothstep(0,s.fade.x,age);
    if(s.fade.y>0) tint.a*=smoothstep(0,s.fade.y,1-age);
    if (diameter<=0 || tint.a<=0) return b;
    float3 v0=s.velocity.xyz+s.variation.xyz*(amount.xyz*2-1);
    float4 u=samples4(birth,seed,3);
    if(s.box.w>0) {
        float y=u.x*2-1, rho=sqrt(saturate(1-y*y));
        float sine,cosine;
        sincos(6.283185307*u.y,sine,cosine);
        v0+=s.box.w*float3(rho*sine,y,rho*cosine);
    }
    float3 p,v;
    ballistic(t,s.velocity.w,v0,s.gravity.xyz,p,v);
    p+=s.box.xyz*(2*r.xyz-1);
    if(any(s.sway.xyz)) {
        float3 phase=6.283185307*samples4(birth,seed,4).xyz;
        float3 a=phase+s.variation.w*t;
        p+=s.sway.xyz*(sin(a)-sin(phase));
        v+=s.sway.xyz*s.variation.w*cos(a);
    }
    float3x3 basis=float3x3(s.rowX.xyz,s.rowY.xyz,s.rowZ.xyz);
    p=mul(basis,p)+float3(s.rowX.w,s.rowY.w,s.rowZ.w);
    v=mul(basis,v);
    b.centerSize=float4(p,diameter);
    b.color=float4(linearColor(tint.rgb)*(s.spin.z>0?s.spin.z:1),tint.a);
    b.streakAngle=float4(v*s.gravity.w,s.spin.x+s.spin.y*t+s.fade.z*u.z);
    b.metadata=float4(s.sheet.x,s.spin.z,s.spin.w,dot(p-frame.eyeTime.xyz,cameraForward.xyz));
    b.region=float4(0,0,1,1);
    if(s.sheet.y>1 || s.sheet.z>1) {
        uint k=s.fade.w>0 ? uint(t*s.fade.w)%s.sheet.w : min(s.sheet.w-1,uint(age*s.sheet.w));
        float2 scale=rcp(float2(s.sheet.yz));
        b.region=float4(float2(k%s.sheet.y,k/s.sheet.y)*scale,scale);
    }
    return b;
}

[numthreads(256,1,1)]
void EmitCS(uint id:SV_DispatchThreadID) {
    if(id>=total) return;
    Billboard b;
    if(id<cpuCount) b=immediate[id];
    else b=makeSprite(id);
    float z=b.metadata.w;
    bool alive=b.centerSize.w>0 && z>=frame.lens.x && z<=frame.lens.y;
    float r=.708*b.centerSize.w+.5*length(b.streakAngle.xyz);
    [unroll] for(uint i=0;i<6;++i) {
        float4 plane=frame.planes[i];
        alive=alive && dot(plane,float4(b.centerSize.xyz,1))+dot(abs(plane.xyz),r)>=-.0001;
    }
    // Positive depth bits sort monotonically. All invalid keys land after
    // the live prefix which the generated draw command actually consumes.
    keys[id]=uint2(alive ? ~asuint(z) : 0xffffffffu,id);
    if(alive) outputSprites[id]=b;
    uint n=WaveActiveCountBits(alive);
    if(WaveIsFirstLane() && n) scratch.InterlockedAdd(4,n);
}

// Stable LSD radix sorting. The counters have a separate row for each
// pass so no second counter-clear dispatch or CPU readback is necessary.
uint counter(uint digit) {return 16 + (shift*4+digit)*4;}
uint bin(uint digit,uint block) {return 528 + (digit*groups+block)*4;}
groupshared uint lanes[128];
[numthreads(256,1,1)]
void RankCS(uint tid:SV_GroupIndex,uint group:SV_GroupID,uint id:SV_DispatchThreadID) {
    if(tid<128) lanes[tid]=0;
    GroupMemoryBarrierWithGroupSync();
    uint2 pair=0;
    uint digit=0;
    uint lane=tid&31, word=tid>>5;
    if(id<total) {
        pair=keys[id];
        digit=(pair.x>>shift)&15;
        InterlockedOr(lanes[digit*8+word],1u<<lane);
    }
    GroupMemoryBarrierWithGroupSync();
    // Logical lane masks use SV_GroupIndex, independent of wave size or
    // hardware thread scheduling. Ties are resolved by original order.
    if(tid<16) {
        uint count=0;
        [unroll] for(uint i=0;i<8;++i) count+=countbits(lanes[tid*8+i]);
        scratch.Store(bin(tid,group),count);
        if(count) scratch.InterlockedAdd(counter(tid),count);
    }
    if(id<total) {
        uint rank=countbits(lanes[digit*8+word]&((1u<<lane)-1));
        [unroll] for(uint j=0;j<7;++j) rank+=j<word ? countbits(lanes[digit*8+j]) : 0;
        keys[id]=uint2(pair.x,pair.y|(rank<<24));
    }
}

groupshared uint sums[256];
groupshared uint base;
[numthreads(256,1,1)]
void ScanCS(uint tid:SV_GroupIndex,uint digit:SV_GroupID) {
    uint stride=(groups+255)/256;
    uint start=tid*stride, stop=min(groups,start+stride);
    uint amount=0;
    [loop] for(uint i=start;i<stop;++i) amount+=scratch.Load(bin(digit,i));
    if(tid==0) {
        uint prior=0;
        [loop] for(uint k=0;k<digit;++k) prior+=scratch.Load(counter(k));
        base=prior;
    }
    sums[tid]=amount;
    GroupMemoryBarrierWithGroupSync();
    [unroll] for(uint step=1;step<256;step<<=1) {
        uint value=tid>=step?sums[tid-step]:0;
        GroupMemoryBarrierWithGroupSync();
        sums[tid]+=value;
        GroupMemoryBarrierWithGroupSync();
    }
    uint index=base+sums[tid]-amount;
    [loop] for(uint j=start;j<stop;++j) {
        uint at=bin(digit,j);
        uint n=scratch.Load(at);
        scratch.Store(at,index);
        index+=n;
    }
}

[numthreads(256,1,1)]
void ScatterCS(uint group:SV_GroupID,uint id:SV_DispatchThreadID) {
    if(id>=total) return;
    uint2 pair=keys[id];
    uint offset=scratch.Load(bin((pair.x>>shift)&15,group));
    ordered[offset+(pair.y>>24)]=uint2(pair.x,pair.y&0xffffffu);
}
