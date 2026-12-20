// Interpolate a real triangle, including per-vertex skinning and instance
// color. The ray scene stores rigid mesh coordinates and deformed world
// coordinates, but material evaluation always takes place in world space.
struct HitVertex {
    float3 p, n;
    float4 tangent, color;
    float2 uv;
};
HitVertex hitVertex(DrawData item, uint index, float4x4 object) {
    MeshVertex v = readVertex(item,index);
    if (item.flags.z != NoOffset) object = mul(object,skinMatrix(item,v));
    HitVertex o;
    o.p = mul(object,float4(v.position,1)).xyz;
    o.p = sway(o.p,item.properties.y,v.uv.y,frame.eyeTime.w);
    float parity;
    o.n = normalMatrix((float3x3)object,v.normal,parity);
    o.tangent = float4(mul((float3x3)object,v.tangent.xyz),v.tangent.w*parity);
    o.color = v.color;
    o.uv = v.uv * item.mapping.xy + item.mapping.zw;
    return o;
}
struct HitSurface {
    float3 n, face, p, base, emission;
    float metal, rough, occlusion;
    float3 dx,dy;
    uint flags;
    Finish finish;
    float coatWeight;
};
float2 chartGradient(float3 step, float3 e, float3 f, float3 inv, float2 s, float2 t) {
    return dot(cross(step,f),inv)*s + dot(cross(e,step),inv)*t;
}
float4 reflectedMap(uint id, float2 uv, float2 dx, float2 dy) {
    if (!id) return 1;
    return filteredMap(id,uv,dx,dy);
}
HitSurface readHit(uint id, uint instance, uint primitive, float2 bary, float3 v, float3 world, float width) {
    DrawData item = draws[id];
    ByteAddressBuffer geometry = ResourceDescriptorHeap[NonUniformResourceIndex(item.geometry.x)];
    uint3 ids = geometry.Load3(item.geometry.z+primitive*12);
    float4x4 object = item.object;
    float4 tint = item.tint;
    if (item.flags.w) {
        float4 paint;
        if (!(instance & WindTrace)) item.properties.y = 0;
        instance &= ~WindTrace;
        object = mul(mul(object,placement(item,instance,paint)),item.node);
        tint *= paint;
    }
    HitVertex a = hitVertex(item,ids.x,object);
    HitVertex b = hitVertex(item,ids.y,object);
    HitVertex c = hitVertex(item,ids.z,object);
    float3 weights = float3(1 - bary.x - bary.y,bary);
    float3 n = a.n*weights.x + b.n*weights.y + c.n*weights.z;
    float4 tangent = a.tangent*weights.x + b.tangent*weights.y + c.tangent*weights.z;
    float2 uv = a.uv*weights.x + b.uv*weights.y + c.uv*weights.z;
    float3 color = a.color.rgb*weights.x + b.color.rgb*weights.y + c.color.rgb*weights.z;
    float3 e = b.p-a.p, f = c.p-a.p;
    float2 s = b.uv-a.uv, t = c.uv-a.uv;
    float3 area = cross(e,f);
    float invLength = rsqrt(max(dot(area,area),1e-26));
    float3 face = area*invLength;
    float3 inv = area*(invLength*invLength);
    // Intersect the cone footprint with the surface and convert both
    // ellipse axes to gradients for anisotropic mip selection.
    float3 axis = cross(face,v);
    axis = dot(axis,axis) > .000001 ? normalize(axis) : normalize(e);
    float3 dx = axis*width;
    float3 dy = cross(face,axis) * (width/max(.09,abs(dot(face,v))));
    float2 du = chartGradient(dx,e,f,inv,s,t);
    float2 dv = chartGradient(dy,e,f,inv,s,t);
    float3 albedo, orm, bump;
    if (item.flags.y & Terrain) readGroundGrad(item,uv,du,dv,albedo,orm,bump);
    else {
        albedo = linearColor(reflectedMap(item.maps.x,uv,du,dv).rgb);
        orm = float3(reflectedMap(item.flags.x,uv,du,dv).r,reflectedMap(item.maps.y,uv,du,dv).gb);
        bump = reflectedMap(item.maps.z,uv,du,dv).rgb;
    }
    if (abs(tangent.w) < .5) {
        float signUV = sign(s.x*t.y-s.y*t.x);
        tangent = float4((e*t.y-f*s.y)*signUV, signUV*sign(dot(n,face)));
    }
    float3 smoothN = n;
    n = applyNormal(n,tangent.xyz,tangent.w,bump,item.maps.z ? item.pbr.z : 0);
    HitSurface hit;
    hit.face = dot(v,face) < 0 ? -face : face;
    hit.n = dot(v,n) < 0 ? -n : n;
    hit.p = world;
    hit.dx = dx;
    hit.dy = dy;
    hit.base = albedo*color*item.factor.rgb*tint.rgb;
    hit.emission = (item.emission.rgb + tint.rgb*item.emission.w) *
                   linearColor(reflectedMap(item.maps.w,uv,du,dv).rgb);
    hit.metal = saturate(item.pbr.x*orm.b);
    hit.rough = clamp(item.pbr.y*orm.g,.075,1.0);
    hit.occlusion = lerp(1,orm.r,item.pbr.w);
    bool front = dot(smoothN,v)>=0;
    projectMaterial(item.flags.y >> 16,world,normalize(front ? smoothN : -smoothN),dx,dy,
                    hit.base,hit.n,hit.rough,hit.metal,hit.occlusion,hit.emission);
    hit.finish = finishAt(item.finish,uv,du,dv,smoothN,tangent,hit.n,front);
    hit.coatWeight = topWeight(hit.finish,v);
    hit.emission *= 1-hit.coatWeight;
    hit.flags = item.flags.y;
    return hit;
}
