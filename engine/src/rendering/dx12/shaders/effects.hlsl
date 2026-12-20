#include "objects.hlsli"
#include "lighting.hlsli"

#include "particle_data.hlsli"
struct Edge {
    float4 left, right, low, high;
};
struct Span {
    Edge a, b;
};
StructuredBuffer<Billboard> billboards : register(t7);
StructuredBuffer<uint2> particleOrder : register(t6);
StructuredBuffer<Span> ribbons : register(t7);

cbuffer Basis : register(b1) {
    float4 rightDepth;
    float4 up;
};
struct EffectsVertex {
    float4 clip : SV_Position;
    float4 color : COLOR0;
    float2 uv : TEXCOORD0;
    nointerpolation float4 options : TEXCOORD1; // sheet, additive, softness, profile
    nointerpolation float4 region : TEXCOORD2;
};
float extinction(float3 world) {
    float3 delta = world - frame.eyeTime.xyz;
    float t = length(delta);
    float weight = 1 - smoothstep(frame.fogWind.x,frame.fogWind.y,t);
    if (frame.airLUT.x) weight = dot(airTransmission(airPath(delta.y/max(t,.00001),t)),luma);
    if (frame.mist.x > 0) {
        float dh = delta.y*frame.mist.z;
        float mass = abs(dh)<.001 ? 1 : (1-exp2(clamp(-dh,-30,30)))/(.693147*dh);
        float density = frame.mist.x*exp2(clamp((frame.mist.y-frame.eyeTime.y)*frame.mist.z,-30,30))*mass;
        weight *= exp(-density*t);
    }
    return weight;
}
uint cornerIndex(uint id) {
    static const uint indices[6] = {0,1,2,2,1,3};
    return indices[id];
}
EffectsVertex billboardCorner(uint id, Billboard s) {
    uint k = cornerIndex(id);
    float2 uv = float2(k&1,k>>1);
    float2 velocity = float2(dot(s.streakAngle.xyz,rightDepth.xyz),dot(s.streakAngle.xyz,up.xyz));
    float streak = length(velocity);
    float2 axis = streak>.0001 ? velocity/streak : float2(cos(s.streakAngle.w),sin(s.streakAngle.w));
    float2 p = (uv.x-.5) * (s.centerSize.w+streak)*axis + (.5-uv.y)*s.centerSize.w*float2(-axis.y,axis.x);
    float3 world = s.centerSize.xyz + rightDepth.xyz*p.x + up.xyz*p.y;
    EffectsVertex result;
    result.clip = mul(frame.vp,float4(world,1));
    result.color = float4(s.color.rgb,s.color.a*extinction(s.centerSize.xyz));
    result.uv = uv*s.region.zw+s.region.xy;
    result.region = s.region;
    result.options = float4(s.metadata.xyz,s.metadata.x>0 ? 0 : 1);
    return result;
}
EffectsVertex BillboardVS(uint id : SV_VertexID, uint instance : SV_InstanceID) {
    return billboardCorner(id,billboards[instance]);
}
EffectsVertex StreamVS(uint id : SV_VertexID, uint instance : SV_InstanceID) {
    return billboardCorner(id,billboards[particleOrder[instance].y]);
}
EffectsVertex RibbonVS(uint id : SV_VertexID, uint instance : SV_InstanceID) {
    uint k = cornerIndex(id);
    Edge s;
    if (k < 2) s = ribbons[instance].a;
    else s = ribbons[instance].b;
    float3 world = (k&1) ? s.right.xyz : s.left.xyz;
    EffectsVertex result;
    result.clip = mul(frame.vp,float4(world,1));
    result.color = (k&1) ? s.high : s.low;
    result.color.a *= extinction(world);
    result.uv = float2(k&1,k>>1);
    result.region = 0;
    result.options = float4(0,1,0,s.left.w);
    return result;
}
float axial(float z) {
    if (frame.ground.w) return lerp(frame.lens.y,frame.lens.x,z);
    return frame.lens.x*frame.lens.y/lerp(frame.lens.x,frame.lens.y,z);
}
float4 sheetSample(EffectsVertex i) {
    Texture2D<float4> source = ResourceDescriptorHeap[NonUniformResourceIndex(uint(i.options.x))];
    float2 du=ddx(i.uv),dv=ddy(i.uv);
    if (all(i.region.zw==1)) return source.SampleGrad(linearClamp,i.uv,du,dv);
    uint w,h;
    source.GetDimensions(w,h);
    float2 extent=float2(w,h);
    // Keep the bilinear footprint inside this frame at both mip levels,
    // including the final visible pixel of a receding particle.
    float2 size=i.region.zw*extent;
    float lod=log2(max(1,max(length(du*extent),length(dv*extent))));
    lod=min(lod,max(0,floor(log2(min(size.x,size.y)))-2));
    float2 guard=(.5 * exp2(ceil(lod)))/extent;
    float2 uv=clamp(i.uv, i.region.xy+guard, i.region.xy+i.region.zw-guard);
    return source.SampleLevel(linearClamp,uv,lod);
}
float4 evaluate(EffectsVertex i,out float coverage) {
    Texture2D<float> depth = ResourceDescriptorHeap[uint(rightDepth.w)];
    float scene = depth[uint2(i.clip.xy)];
    if (i.clip.z < scene) discard;
    float4 color = i.color;
    if (i.options.z > 0)
        color.a *= saturate((axial(scene)-axial(i.clip.z))/i.options.z);
    if (i.options.w == 0) {
        float4 texel = sheetSample(i);
        color *= float4(linearColor(texel.rgb),texel.a);
    } else if (i.options.w == 3) {
        float edge = abs(i.uv.x-.965);
        float fringe = max(.035,.5*fwidth(i.uv.x));
        float rim = (1-smoothstep(0,fringe,edge))*(.035/fringe);
        color.a *= smoothstep(0,.25,i.uv.x)*(1-smoothstep(.97,1,i.uv.x))*(.4+1.4*rim);
    } else {
        float2 local = 2*i.uv-1;
        float radius = i.options.w == 2 ? abs(local.x) : length(local);
        float a = saturate(1-radius);
        color.a *= i.options.y > 0 ? a*a*(.5+2.5*a*a) : smoothstep(0,.65,a);
    }
    // Premultiplied alpha lets sparks and smoke share a depth-sorted
    // draw. A luminous particle contributes energy without hiding the sky.
    coverage=saturate(color.a);
    float opacity = i.options.y > 0 ? 0 : coverage;
    return float4(min(1024,color.rgb*max(0,color.a)),opacity);
}
float4 EffectsPS(EffectsVertex i) : SV_Target {
    float coverage;
    return evaluate(i,coverage);
}
struct Exposed {
    float4 color : SV_Target0;
    float focus : SV_Target1;
};
Exposed EffectsFocusPS(EffectsVertex i) {
    Exposed result;
    float coverage;
    result.color=evaluate(i,coverage);
    result.focus=coverage>=.4 ? i.clip.z : 0;
    return result;
}
