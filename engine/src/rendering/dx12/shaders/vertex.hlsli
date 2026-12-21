StructuredBuffer<float4x4> bones : register(t1);
StructuredBuffer<float> shapes : register(t2);
StructuredBuffer<uint2> instances : register(t3);
#ifdef IFSCAPE_MOTION
StructuredBuffer<MotionData> prior : register(t7);
#endif
cbuffer Args : register(b1) {
    uint drawId;
#ifndef IFSCAPE_TRANSPORT
    float surfaceError;
#endif
#ifdef IFSCAPE_SURFACES
    int2 sampleOrigin;
#endif
#ifdef IFSCAPE_TRANSPORT
    uint phase;
    uint phases;
    float memory;
    int3 gridShift;
    uint refreshPeriod;
    int3 gridOffset;
    uint refreshBand;
    float3 gridAnchor;
    uint liveGrid;
#endif
};

#ifndef IFSCAPE_TRANSPORT
// The full-detail BLAS can protrude past a simplified triangle. The
// support of the transformed error sphere along the face normal is
// error * |M^T n|, much tighter than the longest axis on a flat mesh.
float projectedError(float3 face) {
    if (surfaceError <= 0) return 0;
    return surfaceError * length(mul(face,(float3x3)draws[drawId].object));
}
#endif

struct MeshVertex {
    float3 position;
    float3 normal;
    float2 uv;
    float4 color;
    float4 joints;
    float4 weights;
    float4 tangent;
};
struct Vertex {
    float4 clip : SV_Position;
    centroid float3 world : TEXCOORD0;
    centroid float3 normal : TEXCOORD1;
    centroid float4 tangent : TEXCOORD2;
    centroid float2 uv : TEXCOORD3;
    centroid float4 color : COLOR0;
    nointerpolation float4 tint : COLOR1;
    nointerpolation float weight : TEXCOORD4;
    // A deformed local direction. The face needs its front, while a lock
    // of hair needs a pole from which its strands flow down the surface.
    centroid float3 axis : TEXCOORD6;
#ifdef IFSCAPE_SURFACES
    nointerpolation uint placementId : TEXCOORD5;
#endif
#ifdef IFSCAPE_MOTION
    float4 oldClip : TEXCOORD5;
#endif
};
float3 readShape(uint start) {
    return float3(shapes[start], shapes[start + 1], shapes[start + 2]);
}
MeshVertex readVertex(DrawData item, uint vertexId) {
    ByteAddressBuffer geometry = ResourceDescriptorHeap[NonUniformResourceIndex(item.geometry.x)];
    MeshVertex v = geometry.Load<MeshVertex>(item.geometry.y + 96 * vertexId);
    if (item.morph.w) {
        uint start = vertexId * item.morph.w;
        if (item.morph.x != NoOffset) v.position = readShape(start + item.morph.x);
        if (item.morph.y != NoOffset) v.normal = readShape(start + item.morph.y);
        if (item.morph.z != NoOffset) v.tangent.xyz = readShape(start + item.morph.z);
    }
    if (item.detail.z > 0) {
        v.position.y += (v.joints.x - v.position.y) * item.detail.z;
        v.normal += (v.joints.yzw - v.normal) * item.detail.z;
        v.tangent.xyz = normalize(float3(v.normal.y, -v.normal.x, 0));
    }
    return v;
}
float4x4 skinMatrix(DrawData item, MeshVertex v) {
    uint4 j = uint4(v.joints) + item.flags.z;
    return bones[j.x] * v.weights.x + bones[j.y] * v.weights.y +
           bones[j.z] * v.weights.z + bones[j.w] * v.weights.w;
}
// Same travelling gust as Environment::windAt. The phase is a function of
// position and simulation time, so a camera cut cannot reset the weather.
float2 airflow(float2 p, float time, float2 wind, float amount) {
    if (amount == 0) return wind;
    float s = time - dot(p, wind) * .132;
    float crest = smoothstep(.38, 1, .71*sin(.47*s+.36) + .29*sin(1.13*s-.54));
    float gust = .67 + .22*sin(1.57*s) + .13*sin(3.21*s-.41) + 1.47*crest;
    float turn = .21*sin(1.07*s) + .11*cos(.51*s);
    return wind*lerp(1, gust, amount) + float2(-wind.y,wind.x)*turn*amount;
}
float3 bendPlant(float3 p, float3 root, bool history) {
    float h = max(0,p.y-root.y);
    uint n = uint(history ? frame.breeze.w : frame.breeze.z);
    if (h <= 0 || n == 0) return p;
    float4 extent = history ? frame.oldBrushExtent : frame.brushExtent;
    if (any(root.xz < extent.xy) || any(root.xz > extent.zw)) return p;
    float2 sum=0;
    float total=0;
    float bend=0;
    [loop]
    for (uint j=0; j<n; ++j) {
        float4 at = history ? frame.oldBrushes[2*j] : frame.brushes[2*j];
        float2 d = root.xz-at.xz;
        float r2=dot(d,d);
        if (r2>=at.w*at.w || abs(root.y-at.y)>.88) continue;
        float4 contact = history ? frame.oldBrushes[2*j+1] : frame.brushes[2*j+1];
        float k = (1-smoothstep(min(.04,.1*at.w),at.w,sqrt(r2)))*(1-smoothstep(.18,.88,abs(root.y-at.y)));
        float2 outward = d+contact.xy;
        float strength = k*contact.z;
        float w = strength*strength;
        sum += outward*rsqrt(.009+dot(outward,outward))*strength*w;
        total += w;
        bend = max(bend,abs(strength));
    }
    // Use the placement pivot rather than distance to each petal. A bloom
    // bends with its stem and both detail levels keep their rooted position.
    float2 push = sum/max(.000001,total);
    float tip = smoothstep(0,.57,h);
    p.xz += push*tip;
    p.y -= bend*tip*(.17+.22*tip);
    return p;
}
float3 windOffset(float3 p, float amplitude, float v, float time, float2 wind,
                  float4x4 object, bool instanced, bool history) {
    if (amplitude == 0) return p;
    float gust = history ? frame.breeze.y : frame.breeze.x;
    wind = airflow(p.xz, time, wind, gust);
    if (instanced) p = bendPlant(p, mul(object,float4(0,0,0,1)).xyz, history);
    float big = dot(p.xz, float2(.31, .19)) + time * 1.62;
    float small = dot(p, float3(1.12, 1.45, .82)) + time * 4.42;
    float a = abs(amplitude) * (amplitude < 0 ? saturate(v) : 1);
    p.xz += wind * a * (.55 * sin(big) + .21 * sin(small) + .17 * cos(big * 1.97) + .45*gust);
    p.y += length(wind) * a * (.19 * cos(small) + .11 * sin(small * 2.18));
    return p;
}
float3 sway(float3 p, DrawData item, float v, float4x4 object) {
    return windOffset(p, item.properties.y, v, frame.eyeTime.w, frame.fogWind.zw, object, item.flags.w!=0, false);
}
#ifdef IFSCAPE_MOTION
float4 priorVertex(DrawData item, MotionData m, uint vertexId, uint index) {
    if (m.surface.z == 0) return float4(0, 0, 0, -1);
    item.morph = m.morph;
    item.detail.z = m.surface.y;
    item.flags.z = m.skin.x;
    MeshVertex v = readVertex(item, vertexId);
    float4x4 old = m.object;
    if (item.flags.w) {
        float4 tint;
        old = mul(mul(old, placement(item, index, tint)), item.node);
    } else if (m.skin.x != NoOffset) old = mul(old, skinMatrix(item, v));
    float3 world = mul(old, float4(v.position, 1)).xyz;
    world = windOffset(world, m.surface.x, v.uv.y, frame.previousWind.z, frame.previousWind.xy, old, item.flags.w!=0, true);
    return mul(frame.previousVP, float4(world, 1));
}
float4 projectPrior(DrawData item, uint vertexId, uint instanceId) {
    uint index = 0;
    if (item.flags.w) index = instances[item.range.y + instanceId].x;
    return priorVertex(item, prior[drawId], vertexId, index);
}
float4 velocity(Vertex v, float current) {
    return screenMotion(v.clip, v.oldClip, current);
}
#endif
float3 normalMatrix(float3x3 basis, float3 n, out float parity) {
    float3x3 cofactors = float3x3(cross(basis[1], basis[2]), cross(basis[2], basis[0]), cross(basis[0], basis[1]));
    parity = dot(basis[0], cofactors[0]) < 0 ? -1.0 : 1.0;
    float3 value = mul(cofactors, n);
    return value * (parity * rsqrt(max(dot(value, value), 1e-24)));
}
Vertex MeshVS(uint vertexId : SV_VertexID, uint instanceId : SV_InstanceID) {
    DrawData item = draws[drawId];
    MeshVertex v = readVertex(item, vertexId);
    float4x4 object = item.object;
    Vertex o;
    o.weight = item.detail.y;
    o.tint = item.tint;
#ifdef IFSCAPE_SURFACES
    o.placementId = 0;
#endif
    if (item.flags.w) {
        uint2 entry = instances[item.range.y + instanceId];
#ifdef IFSCAPE_SURFACES
        o.placementId = entry.x + 1;
#endif
        float4 tint;
        object = mul(mul(object, placement(item, entry.x, tint)), item.node);
        o.weight = asfloat(entry.y);
        o.tint *= tint;
    } else if (item.flags.z != NoOffset) {
        object = mul(object, skinMatrix(item, v));
    }
    o.world = sway(mul(object, float4(v.position, 1)).xyz, item, v.uv.y, object);
    o.clip = mul(frame.vp, float4(o.world, 1));
#ifdef IFSCAPE_MOTION
    o.oldClip = projectPrior(item, vertexId, instanceId);
#endif
#if defined(IFSCAPE_MOTION) || defined(IFSCAPE_SURFACES)
    o.clip.xy += frame.raster.zw * frame.screen.zw * float2(2, -2) * o.clip.w;
#endif
    float parity;
    o.normal = normalMatrix((float3x3)object, v.normal, parity);
    o.axis = mul((float3x3)object, (item.flags.y & FiberAxis) ? float3(0, 1, 0) : float3(0, 0, 1));
    o.tangent = float4(mul((float3x3)object, v.tangent.xyz), v.tangent.w * parity);
    o.uv = v.uv * item.mapping.xy + item.mapping.zw;
    o.color = v.color * o.tint * item.factor;
    return o;
}
