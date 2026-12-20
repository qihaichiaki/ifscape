float3 reflectedLight(HitSurface hit, float3 v) {
    if (hit.flags & Unlit) return hit.base + hit.emission;
    bool receive = (hit.flags & ReceiveShadow) != 0;
    float3 n = hit.n;
    float3 diffuse = hit.base * (1 - hit.metal);
    float3 f0 = lerp(hit.finish.dielectric,hit.base,hit.metal);
    float top = hit.coatWeight;
    float3 origin = offsetSurface(hit.p,hit.face,0,0);
    float3 sun = frame.sunDir.xyz;
    float3 direct = frame.sunLight.rgb * layeredLight(hit.finish,top,n,v,sun,diffuse,f0,hit.rough) * cloudShadow(hit.p);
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
            if ((dot(n,l)<=0 && (top<=0 || dot(hit.finish.coatN,l)<=0)) || !any(energy>0)) continue;
            energy *= cookieFilter(lights[k],hit.p,hit.dx,hit.dy);
            if (receive && lights[k].volume.x>0 && any(energy>0))
                energy *= visibility(origin,l,distance(origin,lights[k].origin.xyz));
            direct += layeredLight(hit.finish,top,n,v,l,diffuse,f0,hit.rough)*energy;
        }
    }
    float3 specular,gain;
    float tracedRough;
    float3 indirect = layeredEnvironment(hit.finish,top,hit.p,n,hit.face,v,diffuse,f0,hit.rough,specular,gain,tracedRough);
    return hit.emission + indirect*hit.occlusion + direct;
}
float4 traceScene(float3 start, float3 dir, float width, float cone, float limit) {
    RayDesc ray;
    ray.Origin = start;
    ray.Direction = dir;
    ray.TMin = .00012;
    ray.TMax = max(.0002,limit);
    RayQuery<RAY_FLAG_CULL_BACK_FACING_TRIANGLES | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
    query.TraceRayInline(geometryScene,RAY_FLAG_NONE,2,ray);
    while (query.Proceed()) {
        if (opaqueSample(query.CandidateInstanceID(),query.CandidateInstanceContributionToHitGroupIndex() + query.CandidateGeometryIndex(),
                         query.CandidatePrimitiveIndex(),query.CandidateTriangleBarycentrics()))
            query.CommitNonOpaqueTriangleHit();
    }
    if (query.CommittedStatus()==COMMITTED_NOTHING) return 0;
    float t = query.CommittedRayT();
    HitSurface hit = readHit(query.CommittedInstanceID(),query.CommittedInstanceContributionToHitGroupIndex() + query.CommittedGeometryIndex(),
                             query.CommittedPrimitiveIndex(),query.CommittedTriangleBarycentrics(),-dir,
                             start+dir*t,width+cone*t);
    float3 light = reflectedLight(hit,-dir);
    return float4(clamp(light,0,128),t);
}
