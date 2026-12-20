// Radiance leaving the first diffuse hit. A light source or the sky
// contributes once. Glossy lobes, post effects, exposure, authored fill
// and reflection probes never feed back into the diffuse solution.
float3 diffuseExit(HitSurface hit) {
    if (hit.flags & Unlit) return hit.base + hit.emission;
    float3 matte = saturate(hit.base) * (1-hit.metal) * (1-hit.finish.dielectric) * (1-hit.coatWeight);
    bool receive = (hit.flags & ReceiveShadow) != 0;
    float3 origin = offsetSurface(hit.p,hit.face,0,0);
    float3 sun = frame.sunDir.xyz;
    float3 direct = frame.sunLight.rgb * saturate(dot(hit.n,sun)) * cloudShadow(hit.p);
    if (receive && frame.sunLight.w > 0 && any(direct > 0))
        direct *= visibility(origin,sun,frame.traceSettings.y);
    uint3 cells = reflectedCells(hit.p);
    [loop]
    for (uint word=0; word<frame.lightGrid.z; ++word) {
        uint mask = lightBits(cells,word);
        [loop]
        while (mask) {
            uint k = word*32 + firstbitlow(mask);
            mask &= mask-1;
            float3 l;
            float3 energy = localRadiance(lights[k],hit.p,l);
            energy *= saturate(dot(hit.n,l));
            if (!any(energy>0)) continue;
            energy *= cookieFilter(lights[k],hit.p,hit.dx,hit.dy);
            if (receive && lights[k].volume.x>0 && any(energy>0))
                energy *= visibility(origin,l,distance(origin,lights[k].origin.xyz));
            direct += energy;
        }
    }
    float4 bounce = fieldDiffuse(hit.p,hit.n,hit.face);
    return hit.emission + matte * (direct/Pi + bounce.rgb*bounce.a*hit.occlusion);
}
float4 traceProbe(float3 start, float3 dir, float cone) {
    RayDesc ray;
    ray.Origin = start;
    ray.Direction = dir;
    ray.TMin = .0001;
    ray.TMax = frame.traceSettings.y;
    RayQuery<RAY_FLAG_CULL_BACK_FACING_TRIANGLES | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
    query.TraceRayInline(geometryScene,RAY_FLAG_NONE,2,ray);
    while (query.Proceed()) {
        if (opaqueSample(query.CandidateInstanceID(),query.CandidateInstanceContributionToHitGroupIndex() + query.CandidateGeometryIndex(),
                         query.CandidatePrimitiveIndex(),query.CandidateTriangleBarycentrics()))
            query.CommitNonOpaqueTriangleHit();
    }
    if (query.CommittedStatus()==COMMITTED_NOTHING) return float4(skyRadiance(dir,false),1);
    float t = query.CommittedRayT();
    HitSurface hit = readHit(query.CommittedInstanceID(),query.CommittedInstanceContributionToHitGroupIndex() + query.CommittedGeometryIndex(),
                             query.CommittedPrimitiveIndex(),query.CommittedTriangleBarycentrics(),-dir,
                             start+dir*t,cone*t);
    return float4(clamp(diffuseExit(hit),0,65504),saturate(t*frame.fieldSpacing.w));
}
