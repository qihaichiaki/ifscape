RaytracingAccelerationStructure geometryScene : register(t6);

// MASK materials need the same texture coordinates, vertex paint and
// placement tint on a ray as on a rasterized pixel.
bool opaqueSample(uint id, uint instance, uint triangleId, float2 bary) {
    DrawData item = draws[id];
    ByteAddressBuffer geometry = ResourceDescriptorHeap[NonUniformResourceIndex(item.geometry.x)];
    uint3 indices = geometry.Load3(item.geometry.z + triangleId * 12);
    float3 weights = float3(1 - bary.x - bary.y, bary);
    float2 uv = 0;
    float alpha = 0;
    [unroll]
    for (uint j = 0; j < 3; ++j) {
        uint start = item.geometry.y + indices[j] * 96;
        uv += asfloat(geometry.Load2(start + 24)) * weights[j];
        alpha += asfloat(geometry.Load(start + 44)) * weights[j];
    }
    alpha *= item.factor.a * item.tint.a;
    if (item.flags.w) {
        float4 tint;
        placement(item, instance & ~WindTrace, tint);
        alpha *= tint.a;
    }
    if (item.maps.x) {
        Texture2D tex = ResourceDescriptorHeap[NonUniformResourceIndex(item.maps.x)];
        alpha *= tex.SampleLevel(tiled, uv * item.mapping.xy + item.mapping.zw, 0).a;
    }
    return alpha >= item.properties.x;
}
float3 offsetSurface(float3 p, float3 n, float3 worldDx, float3 worldDy) {
    float3 face = cross(worldDx, worldDy);
    float len = dot(face, face);
    face = len > 1e-26 ? face * rsqrt(len) : n;
    if (dot(n, face) < 0) face = -face;
    float3 extent = abs(p);
    float bias = .00012 + .000002 * max(extent.x, max(extent.y, extent.z));
    return p + face * bias;
}
float visibility(float3 origin, float3 direction, float reach) {
    RayDesc ray;
    ray.Origin = origin;
    ray.Direction = direction;
    ray.TMin = .0001;
    ray.TMax = max(reach - .0002, .0002);
    RayQuery<RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
    query.TraceRayInline(geometryScene, RAY_FLAG_NONE, 1, ray);
    while (query.Proceed()) {
        if (opaqueSample(query.CandidateInstanceID(), query.CandidateInstanceContributionToHitGroupIndex() + query.CandidateGeometryIndex(),
                         query.CandidatePrimitiveIndex(), query.CandidateTriangleBarycentrics()))
            query.CommitNonOpaqueTriangleHit();
    }
    return query.CommittedStatus() == COMMITTED_TRIANGLE_HIT ? 0 : 1;
}

// Sample a disk normal to the shadow ray. A finite emitter produces
// contact-hardening shadows without a screen-space search for blockers.
float diskVisibility(float3 origin, float3 direction, float reach, float spread, float2 pixel, uint light) {
    if (spread <= .00001) return visibility(origin, direction, reach);
    float3 axis = abs(direction.y) < .95 ? float3(0,1,0) : float3(0,0,1);
    float3 u = normalize(cross(direction, axis)), v = cross(direction, u);
    bool temporal = frame.previousWind.w > 1;
    uint count = temporal ? 4 : 16;
    float noise = frac(52.982 * frac(dot(pixel, float2(.06711056,.00583715))));
    float phase = frac(noise + light * .72361 + (temporal ? frame.lens.w * .618034 : 0));
    float offset = frac(noise * 7.15 + (temporal ? frame.lens.w * .381966 : 0));
    float total = 0;
    [loop]
    for (uint i=0; i<count; ++i) {
        float angle = phase * 6.2831853 + i * 2.399963;
        float r = min(.45, spread) * sqrt((i + offset) / count);
        float3 ray = direction + r * (u * cos(angle) + v * sin(angle));
        // The unnormalized direction puts the light disk exactly at reach.
        total += visibility(origin, ray, reach);
    }
    return total / count;
}
