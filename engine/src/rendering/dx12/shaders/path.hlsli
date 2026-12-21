// The same deterministic path serves camera transmission, reflections,
// water and probe capture. A small stack handles nested closed shells.
// Each entry is a one-based material row, so scales and UV charts need
// no special treatment once the ray is in world space.
struct LightPath {
    float3 origin, dir;
    uint4 media;
    float3 weight;
    float width, spread, skip;
};
LightPath lightPath(float3 start, float3 dir, float width, float spread) {
    LightPath path;
    path.origin = start;
    path.dir = dir;
    path.media = 0;
    path.weight = 1;
    path.width = width;
    path.spread = spread;
    path.skip = .00012;
    return path;
}
float mediumIOR(uint key) {
    if (!key) return 1;
    return finishes[key-1].brush.w;
}
float dielectricThrough(float ratio, float ci, float ct) {
    if (ratio == 1) return 1;
    float rs = (ratio*ci - ct)/max(.000001,ratio*ci + ct);
    float rp = (ci - ratio*ct)/max(.000001,ci + ratio*ct);
    return saturate(1 - .5 * (rs*rs + rp*rp));
}
void crossInterface(inout LightPath path, float3 p, float3 face, float3 normal,
                    uint key, bool front) {
    FinishData m = finishes[key-1];
    bool solid = m.thickness > 0;
    uint4 next = front ? uint4(key,path.media.xyz) : uint4(path.media.yzw,0);
    float inside = clamp(m.brush.w,1,10000);
    float etaI = solid && !front && !path.media.x ? inside : mediumIOR(path.media.x);
    float etaT = !solid || front ? inside : mediumIOR(next.x);
    float ratio = clamp(etaI/etaT,.0001,10000);
    // Reject normals that would make an outgoing ray emerge on the
    // wrong side of the triangle, especially at grazing incidence.
    float3 n = dot(normal,path.dir) >= 0 ? face : normal;
    float ci = saturate(-dot(n,path.dir));
    float ct2 = 1 - ratio*ratio*(1-ci*ci);
    float ct = sqrt(max(0,ct2));
    float3 direction = ratio*path.dir + (ratio*ci-ct)*n;
    if (solid && ct2>=0 && dot(direction,face)>0) {
        n = face;
        ci = saturate(-dot(n,path.dir));
        ct2 = 1 - ratio*ratio*(1-ci*ci);
        ct = sqrt(max(0,ct2));
        direction = ratio*path.dir + (ratio*ci-ct)*n;
    }
    if (ct2 < 0) {
        // Total internal reflection, both the medium and weight survive.
        float3 bounced = reflect(path.dir,n);
        path.dir = dot(bounced,face)>0 ? bounced : reflect(path.dir,face);
    } else {
        path.weight *= dielectricThrough(ratio,ci,ct);
        if (solid) {
            path.media = next;
            path.dir = normalize(direction);
        }
    }
    // Measure from the physical interface. Translating the origin inward
    // artificially shortens thin volumes, especially at grazing angles.
    // Exclude the uncertainty interval along the new ray instead.
    path.origin = p;
    float error = .000003 + .0000008 * dot(abs(p),abs(face));
    path.skip = error / max(.04,abs(dot(path.dir,face)));
}
#ifndef IFSCAPE_EMIT
struct PathContact {
    uint id, instance, primitive;
    float2 bary;
};
float4 followLight(LightPath path, float limit, bool through, out PathContact contact) {
    contact = (PathContact)0;
    float3 result = 0;
    float first = 0, total = 0;
    [loop]
    for (uint step=0; step<10; ++step) {
        RayDesc ray;
        ray.Origin = path.origin;
        ray.Direction = path.dir;
        ray.TMin = path.skip;
        ray.TMax = max(path.skip,limit-total);
        RayQuery<RAY_FLAG_CULL_BACK_FACING_TRIANGLES | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
        query.TraceRayInline(geometryScene,RAY_FLAG_NONE,2,ray);
        while (query.Proceed()) {
            if (opaqueSample(query.CandidateInstanceID(),query.CandidateInstanceContributionToHitGroupIndex() + query.CandidateGeometryIndex(),
                             query.CandidatePrimitiveIndex(),query.CandidateTriangleBarycentrics()))
                query.CommitNonOpaqueTriangleHit();
        }
        if (query.CommittedStatus()==COMMITTED_NOTHING) {
#ifndef IFSCAPE_TRANSPORT
            if (!through && !step) return 0;
#endif
            result += path.weight * skyRadiance(path.dir,false);
            total = limit;
            break;
        }
        float t = query.CommittedRayT();
        total += t;
        if (!step) first = t;
        path.width += path.spread*t;
        uint id = query.CommittedInstanceID();
        uint instance = query.CommittedInstanceContributionToHitGroupIndex() + query.CommittedGeometryIndex();
        if (!step) {
            contact.id = id;
            contact.instance = instance;
            contact.primitive = query.CommittedPrimitiveIndex();
            contact.bary = query.CommittedTriangleBarycentrics();
        }
        bool front = query.CommittedTriangleFrontFace();
        HitSurface hit = readHit(id,instance,query.CommittedPrimitiveIndex(),query.CommittedTriangleBarycentrics(),
                                 -path.dir,path.origin + path.dir*t,path.width);
        if (path.media.x)
            path.weight *= remainingLight(finishes[path.media.x-1].absorption,t);
        bool leaving = !front && (hit.flags & VolumeBoundary);
#ifdef IFSCAPE_SOLID
        leaving = false;
#endif
        if (!leaving) {
#ifdef IFSCAPE_TRANSPORT
            float3 local = diffuseExit(hit);
#else
            float3 local = reflectedLight(hit,-path.dir);
            if (through) local = fogFrom(clamp(local,0,128),path.dir,t,path.origin.y);
#endif
            result += path.weight * local;
            if (hit.finish.transmission<=0) break;
            path.weight *= saturate(hit.base) * (1-hit.metal) * hit.finish.transmission * (1-hit.coatWeight);
        }
        if (total >= limit || !any(path.weight>.0001)) break;
        crossInterface(path,hit.p,hit.face,hit.n,draws[id].finish,front);
    }
#ifdef IFSCAPE_TRANSPORT
    return float4(clamp(result,0,65504), saturate(total*frame.fieldSpacing.w));
#else
    return float4(clamp(result,0,128),through ? total : first);
#endif
}
float4 followLight(LightPath path, float limit, bool through) {
    PathContact unused;
    return followLight(path,limit,through,unused);
}
#endif
