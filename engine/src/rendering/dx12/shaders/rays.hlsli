RaytracingAccelerationStructure geometryScene : register(t6);

// MASK materials need the same texture coordinates, vertex paint and
// placement tint on a ray as on a rasterized pixel.
float4 shadowMap(uint index, float2 uv) {
    if (!index) return 1;
    Texture2D tex = ResourceDescriptorHeap[NonUniformResourceIndex(index)];
    return tex.SampleLevel(tiled,uv,0);
}
float4 shadowPoint(DrawData item, uint instance, uint triangleId, float2 bary, out float2 uv) {
    ByteAddressBuffer geometry = ResourceDescriptorHeap[NonUniformResourceIndex(item.geometry.x)];
    uint3 indices = geometry.Load3(item.geometry.z + triangleId * 12);
    float3 weights = float3(1 - bary.x - bary.y, bary);
    uv = 0;
    float4 color = 0;
    [unroll]
    for (uint j = 0; j < 3; ++j) {
        uint start = item.geometry.y + indices[j] * 96;
        uv += asfloat(geometry.Load2(start + 24)) * weights[j];
        color += asfloat(geometry.Load4(start + 32)) * weights[j];
    }
    color *= item.factor * item.tint;
    if (item.flags.w) {
        float4 tint;
        placement(item, instance & ~WindTrace, tint);
        color *= tint;
    }
    uv = uv * item.mapping.xy + item.mapping.zw;
    float4 albedo = shadowMap(item.maps.x,uv);
    return color * float4(linearColor(albedo.rgb),albedo.a);
}
bool opaqueSample(uint id, uint instance, uint triangleId, float2 bary) {
    DrawData item = draws[id];
    float2 uv;
    return shadowPoint(item,instance,triangleId,bary,uv).a >= item.properties.x;
}
float3 faceNormal(float3 n, float3 worldDx, float3 worldDy) {
    float3 face = cross(worldDx, worldDy);
    float len = dot(face, face);
    face = len > 1e-26 ? face * rsqrt(len) : n;
    if (dot(n, face) < 0) face = -face;
    return face;
}
float3 offsetSurface(float3 p, float3 n, float3 worldDx, float3 worldDy, float deviation=0) {
    float3 face = faceNormal(n,worldDx,worldDy);
    float3 extent = abs(p);
    float bias = .00012 + .000002 * max(extent.x, max(extent.y, extent.z));
    return p + face * (bias + deviation);
}
#ifdef IFSCAPE_RECEIVER
float3 offsetReceiver(float3 p, float3 n, float3 dx, float3 dy) {
    float3 face = faceNormal(n,dx,dy);
    return offsetSurface(p,face,0,0,projectedError(face));
}
#endif
float3 remainingLight(float4 filter, float t) {
    if (filter.w <= 0) return 1;
    return exp2(log2(max(filter.rgb,1e-12)) * (t / max(1e-12,filter.w)));
}
// A direct-light connection is straight: account for colored attenuation
// without pretending to solve the inverse path for refractive caustics.
// Visit nearest boundaries in order. Never integrate unordered candidates,
// which are allowed to repeat or disappear behind an opaque candidate.
float3 filteredVisibility(RayDesc ray, float redirect) {
    uint4 media = 0;
    float3 weight = 1;
    float previous = 0, scale = length(ray.Direction);
    [loop]
    for (uint step=0; step<10; ++step) {
        RayQuery<RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
        query.TraceRayInline(geometryScene, RAY_FLAG_NONE, 5, ray);
        while (query.Proceed()) {
            if (!opaqueSample(query.CandidateInstanceID(), query.CandidateInstanceContributionToHitGroupIndex()+query.CandidateGeometryIndex(),
                             query.CandidatePrimitiveIndex(),query.CandidateTriangleBarycentrics())) continue;
            if (!(draws[query.CandidateInstanceID()].flags.y & Transmissive)) return 0;
            query.CommitNonOpaqueTriangleHit();
        }
        bool missed = query.CommittedStatus()==COMMITTED_NOTHING;
        float t = missed ? ray.TMax : query.CommittedRayT();
        if (media.x)
            weight *= remainingLight(finishes[media.x-1].absorption,(t-previous)*scale);
        if (missed) return weight;
        DrawData item = draws[query.CommittedInstanceID()];
        if (!(item.flags.y & Transmissive)) return 0;
        // At the receiver, suppress the straight connection once, only
        // if glass between us and the emission plane redirected this light.
        if (redirect > 0 && !step &&
            dot(ray.Origin + t * ray.Direction - frame.focusRegion.xyz, frame.sunDir.xyz) < frame.focusRegion.w) {
            if (redirect >= 1) return 0;
            weight *= 1 - redirect;
        }
        FinishData m = finishes[item.finish-1];
        weight *= 1-m.coat.w;
        if ((item.flags.y & VolumeBoundary) && !query.CommittedTriangleFrontFace()) {
            if (!media.x) weight *= remainingLight(m.absorption,t*scale);
            media = uint4(media.yzw,0);
        } else {
            float2 uv;
            float4 base = shadowPoint(item,query.CommittedInstanceContributionToHitGroupIndex()+query.CommittedGeometryIndex(),
                                    query.CommittedPrimitiveIndex(),query.CommittedTriangleBarycentrics(),uv);
            float metal = saturate(item.pbr.x*shadowMap(item.maps.y,uv).b);
            weight *= saturate(base.rgb)*(1-metal)*m.refraction*shadowMap(m.refractionMap,uv).r;
            if (item.flags.y & VolumeBoundary) media = uint4(item.finish,media.xyz);
        }
        if (!any(weight>.0001)) return 0;
        previous = t;
        ray.TMin = t + max(.00001, .000001*t);
        if (ray.TMin >= ray.TMax) return weight;
    }
    return 0;
}
float3 visibility(float3 origin, float3 direction, float reach, float redirect = 0) {
    RayDesc ray;
    ray.Origin = origin;
    ray.Direction = direction;
    ray.TMin = .0001;
    ray.TMax = max(reach - .0002, .0002);
#if !defined(IFSCAPE_BASIC) && !defined(IFSCAPE_SOLID)
    if (frame.transmitted.w) return filteredVisibility(ray, redirect);
#endif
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
float3 diskVisibility(float3 origin, float3 direction, float reach, float spread, float2 pixel, uint light, float redirect = 0) {
    if (spread <= .00001) return visibility(origin, direction, reach, redirect);
    float3 axis = abs(direction.y) < .95 ? float3(0,1,0) : float3(0,0,1);
    float3 u = normalize(cross(direction, axis)), v = cross(direction, u);
    bool temporal = frame.previousWind.w > 1;
    bool adaptive = frame.rayBudget.x != 0;
    uint count = adaptive ? frame.rayBudget.x : temporal ? 4 : 16;
    float noise = frac(52.982 * frac(dot(pixel, float2(.06711056,.00583715))));
    float phase = frac(noise + light * .72361 + (temporal ? frame.lens.w * .618034 : 0));
    float offset = frac(noise * 7.15 + (temporal ? frame.lens.w * .381966 : 0));
    float3 total = 0;
    [loop]
    for (uint i=0; i<count; ++i) {
        float angle = phase * 6.2831853 + i * 2.399963;
        // The first point must represent the entire disk, not its centre.
        // Rotating all radial strata together preserves coverage on refinement.
        float radius = adaptive ? frac(offset + float(i)/count) : (i + offset) / count;
        float r = min(.45, spread) * sqrt(radius);
        float3 ray = direction + r * (u * cos(angle) + v * sin(angle));
        // The unnormalized direction puts the light disk exactly at reach.
        total += visibility(origin, ray, reach, redirect);
        // In a penumbra, or under coloured transmission, retain every tap.
        if (adaptive && i == 0 && (WaveActiveAllTrue(all(total == 1)) || WaveActiveAllTrue(all(total == 0))))
            return total;
    }
    return total / count;
}
