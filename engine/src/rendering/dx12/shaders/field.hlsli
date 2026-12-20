// FieldSample has nine padded RGB SH coefficients followed by the
// octahedral 16x16 map of normalized distance moments (RG16 UNORM).
static const uint FieldStride = 1168, MomentOffset = 144;
// SH coefficients have spare fourth channels. Rows 3..5 hold a world
// displacement, and row 6 marks cells too deep inside a solid to sample.
float4 fieldPlacement(ByteAddressBuffer data, uint base) {
    return asfloat(uint4(data.Load(base+60),data.Load(base+76),data.Load(base+92),data.Load(base+108)));
}
float2 fieldMoment(ByteAddressBuffer data, uint base, int2 p) {
    // The two edges of each octahedron meet in reverse order.
    if (p.x < 0 || p.x > 15) p = int2(clamp(p.x,0,15),15-p.y);
    if (p.y < 0 || p.y > 15) p = int2(15-p.x,clamp(p.y,0,15));
    uint packed = data.Load(base + MomentOffset + 4 * (16*p.y+p.x));
    return float2(packed & 0xffffu, packed >> 16) / 65535.0;
}
float2 fieldDepth(ByteAddressBuffer data, uint base, float3 ray) {
    float2 uv = ray.xy / max(dot(abs(ray),1),1e-6);
    if (ray.z < 0) uv = (1 - abs(uv.yx)) * select(uv >= 0, 1.0, -1.0);
    float2 st = uv * 8 + 7.5;
    int2 p = int2(floor(st));
    float2 f = frac(st);
    return lerp(lerp(fieldMoment(data,base,p),fieldMoment(data,base,p+int2(1,0)),f.x),
                lerp(fieldMoment(data,base,p+int2(0,1)),fieldMoment(data,base,p+1),f.x),f.y);
}
float3 fieldSH(ByteAddressBuffer data, uint base, float3 n, out float4 placement) {
    float3 rgb = asfloat(data.Load3(base));
    rgb += asfloat(data.Load3(base+16)) * n.y;
    rgb += asfloat(data.Load3(base+32)) * n.z;
    float4 a = asfloat(data.Load4(base+48)), b = asfloat(data.Load4(base+64));
    float4 c = asfloat(data.Load4(base+80)), d = asfloat(data.Load4(base+96));
    placement = float4(a.w,b.w,c.w,d.w);
    rgb += a.rgb * n.x;
    rgb += b.rgb * (n.x*n.y);
    rgb += c.rgb * (n.y*n.z);
    rgb += d.rgb * (3*n.z*n.z-1);
    rgb += asfloat(data.Load3(base+112)) * (n.z*n.x);
    rgb += asfloat(data.Load3(base+128)) * (n.x*n.x-n.y*n.y);
    return max(0, rgb);
}
float4 fieldDiffuse(float3 world, float3 n, float3 face) {
    [branch]
    if (frame.fieldMix.x <= 0) return 0;
    float3 spacing = frame.fieldSpacing.xyz;
    float3 extent = frame.fieldSize.xyz - 1;
    float3 query = world - frame.fieldOrigin.xyz;
    float3 edge = max(-query/spacing,query/spacing-extent);
    float fade = 1 - smoothstep(.5,1,max(edge.x,max(edge.y,edge.z)));
    // No front-side probes at the outer shell of a closed room. Keep
    // the original ambient there, even with strong normal mapping.
    float3 corner = clamp(query+sign(face)*spacing,0,extent*spacing);
    fade *= smoothstep(-.3*dot(abs(face),spacing),0,dot(corner-query,face));
    if (fade <= 0) return 0;
    query += face * (frame.fieldOrigin.w * min(spacing.x,min(spacing.y,spacing.z)));
    float3 grid = clamp(query / spacing,0,extent);
    uint3 cell = uint3(grid);
    float3 f = frac(grid);
    ByteAddressBuffer data = ResourceDescriptorHeap[frame.fieldSize.w];
    float3 rgb = 0;
    float sum = 0;
    [loop]
    for (uint k=0;k<8;++k) {
        uint3 offset = uint3(k&1,(k>>1)&1,k>>2);
        float3 weights = lerp(1-f,f,offset);
        float w = weights.x*weights.y*weights.z;
        if (w <= 0) continue;
        uint3 q = cell+offset;
        uint base = FieldStride * (q.x+frame.fieldSize.x*(q.y+frame.fieldSize.y*q.z));
        float4 correction;
        float3 radiance = fieldSH(data,base,n,correction);
        if (correction.w > 0) continue;
        float3 delta = query - q*spacing - correction.xyz;
        float d = length(delta);
        float3 direction = delta / max(d,1e-5);
        float2 m = fieldDepth(data,base,direction);
        float beyond = max(d*frame.fieldSpacing.w-m.x-.005,0);
        float variance = max(.00003,m.y-m.x*m.x);
        float visibility = variance / (variance+beyond*beyond);
        float facing = .5-.5*dot(n,direction);
        w *= (.08+facing*facing)*visibility*visibility*visibility;
#ifdef IFSCAPE_TRANSPORT
        // Small errors in the visibility bound feed back through every
        // bounce. Reject probes beyond a blocker more conservatively.
        w *= 1-smoothstep(.003,.028,beyond);
#endif
        rgb += w*radiance;
        sum += w;
    }
    // A small denominator floor limits leaks when every probe is occluded.
    return float4(rgb*(frame.fieldMix.y/max(sum,.001)),frame.fieldMix.x*fade);
}
