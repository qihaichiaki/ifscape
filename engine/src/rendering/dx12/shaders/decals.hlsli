// The clip volume is a centred unit box. Rows contain world -> projector
// coordinates, with +Z pointing out of the receiving face. Gradients come
// from the unprojected surface, before any list traversal or clipping.
float4 decalMap(uint key,float2 uv,float2 dx,float2 dy) {
    Texture2D<float4> image = ResourceDescriptorHeap[NonUniformResourceIndex(key)];
    return image.SampleGrad(linearClamp,uv,dx,dy);
}
uint projectMaterial(uint mask,float3 world,float3 facing,float3 dx,float3 dy,
                     inout float3 base,inout float3 n,inout float rough,inout float metal,
                     inout float occlusion,inout float3 emission) {
    [branch] if (!frame.decals.y || !mask) return 0;
    ByteAddressBuffer table = ResourceDescriptorHeap[frame.decals.x];
    if (any(world < asfloat(table.Load3(0))) || any(world > asfloat(table.Load3(16)))) return 0;
    uint4 cell = table.Load4(32);
    [loop] while (cell.x != 3) {
        uint child = world[cell.x] <= asfloat(cell.y) ? cell.z : cell.w;
        cell = table.Load4(32 + child * 16);
    }
    float4 p = float4(world,1);
    uint top = 0;
    [loop] for (uint i = 0; i < cell.w; ++i) {
        uint key = table.Load(frame.decals.z + (cell.z + i)*4);
        uint row = frame.decals.w + key * 112;
        uint4 maps = table.Load4(row + 96);
        if (!(maps.w & mask)) continue;
        float4 x = asfloat(table.Load4(row));
        float4 y = asfloat(table.Load4(row + 16));
        float4 z = asfloat(table.Load4(row + 32));
        float3 local = float3(dot(x,p),dot(y,p),dot(z,p));
        if (any(abs(local) > .5)) continue;
        float4 blend = asfloat(table.Load4(row + 80));
        float alpha = blend.w > 0 ? saturate((dot(facing,normalize(z.xyz)) - blend.y)*blend.w) : 1;
        if (blend.z > 0) alpha *= saturate((.5-abs(local.z)) / blend.z);
        if (alpha <= 0) continue;
        float2 uv = float2(.5+local.x,.5-local.y);
        float2 du = float2(dot(dx,x.xyz),-dot(dx,y.xyz));
        float2 dv = float2(dot(dy,x.xyz),-dot(dy,y.xyz));
        float4 paint = asfloat(table.Load4(row + 48));
        if (maps.x) {
            float4 sample = decalMap(maps.x,uv,du,dv);
            paint *= float4(linearColor(sample.rgb),sample.a);
        }
        alpha *= paint.a;
        if (alpha <= 0) continue;
        float4 material = asfloat(table.Load4(row + 64));
        if (blend.x>0 || material.w>0 || maps.z || any(material.xy>=0) || (maps.y && material.z>0))
            top = key + 1;
        float weight = alpha * blend.x;
        base = lerp(base,paint.rgb,weight);
        emission = emission*(1-weight) + paint.rgb*(material.w*alpha);
        if (maps.z) {
            float3 orm = decalMap(maps.z,uv,du,dv).rgb;
            occlusion *= lerp(1,orm.r,alpha);
            material.xy = orm.bg * (select(material.xy < 0, float2(1,1), material.xy));
        }
        if (material.x >= 0) metal = lerp(metal,material.x,alpha);
        if (material.y >= 0) rough = lerp(rough,max(.075,material.y),alpha);
        if (maps.y && material.z > 0) {
            // Overlay detail in the receiver's current tangent plane. A flat
            // sample keeps the incoming relief even on a strongly tilted wall.
            float handed = dot(cross(n,x.xyz),y.xyz) < 0 ? -1 : 1;
            float3 bump = decalMap(maps.y,uv,du,dv).rgb;
            float3 perturbed = applyNormal(n,x.xyz,handed,bump,material.z);
            float3 combined = lerp(n,perturbed,alpha);
            if (dot(combined,combined)>1e-12) n = normalize(combined);
        }
    }
    return top;
}
