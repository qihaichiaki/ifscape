#define IFSCAPE_EMIT
#include "objects.hlsli"
#include "vertex.hlsli"
#include "lighting.hlsli"
#include "material.hlsli"
#include "rays.hlsli"
#include "hit.hlsli"
#include "path.hlsli"
#include "flux.hlsli"

RWByteAddressBuffer field : register(u0);

[numthreads(16, 16, 1)]
void ClearFluxCS(uint3 cell : SV_DispatchThreadID) {
    if (all(cell.xy == 0)) field.Store(fluxMaskOffset(), 0);
    field.Store4((cell.x + cell.y * frame.photons.z) * 16, 0);
}
void deposit(uint key, float3 flux) {
    uint3 power = uint3(round(flux * FluxUnits));
    if (!any(power)) return;
    uint address = fluxAddress(key);
    [loop]
    for (uint i = 0; i < FluxAttempts; ++i) {
        uint slot = (address & frame.photons.y) * 16;
        uint previous;
        field.InterlockedCompareExchange(slot, 0, key, previous);
        if (previous == 0 || previous == key) {
            field.InterlockedAdd(slot + 4, power.x);
            field.InterlockedAdd(slot + 8, power.y);
            field.InterlockedAdd(slot + 12, power.z);
            return;
        }
        address += i + 1;
    }
}
float3 footprint(float f) {
    // Quadratic B-spline with constant variance for every subcell phase.
    // Crossing a node should not cause a pulse in a moving hot spot.
    return float3(.5*(.5-f)*(.5-f), .75-f*f, .5*(.5+f)*(.5+f));
}
void distribute(FluxChart chart, float3 power) {
    int2 nearest = int2(floor(frac(chart.q.xy) + .5));
    float2 d = frac(chart.q.xy) - float2(nearest);
    float3 xw = footprint(d.x), yw = footprint(d.y);
    float3 flux = saturate(power) * (.25 * chart.projected);
    [loop]
    for (int y = -1; y <= 1; ++y)
        [loop]
        for (int x = -1; x <= 1; ++x)
            deposit(fluxKey(chart, nearest + int2(x,y)), flux * xw[x+1] * yw[y+1]);
}
struct Photon {
    float3 p, face, power;
    float variance;
    uint receiver;
};
Photon emitPhoton(uint2 cell) {
    Photon miss = (Photon)0;
    // Propagate the variance of the footprint and the angular distribution
    // separately. A uniform solar disc has variance r^2/4 on each axis.
    float aperture = min(.45, .02 * frame.sunDir.w * frame.traceSettings.x);
    float angle2 = .25 * aperture * aperture;
    float variance = 0, covariance = 0;
    float3 sun = frame.sunDir.xyz;
    float3 u = normalize(cross(sun, abs(sun.y) < .95 ? float3(0,1,0) : float3(0,0,1)));
    float3 v = cross(sun,u);
    float radius = frame.focusRegion.w;
    float pitch = (2 * radius) / frame.photons.z;
    float2 tile = (float2(cell.xy) + .5 - .5 * frame.photons.z) * pitch;
    float3 source = frame.focusRegion.xyz + sun * radius + u * tile.x + v * tile.y;
    LightPath path = lightPath(source, -sun, pitch, 0);
    path.skip = .000002;
    [loop]
    for (uint step = 0; step < 10; ++step) {
        RayDesc ray;
        ray.Origin = path.origin;
        ray.Direction = path.dir;
        ray.TMin = path.skip;
        ray.TMax = radius * 3;
        // The first interaction must be a shadow caster. After refraction
        // a non-casting surface can still receive the focused light.
        RayQuery<RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
        query.TraceRayInline(geometryScene, RAY_FLAG_NONE, step == 0 ? 5 : 2, ray);
        while (query.Proceed()) {
            if (opaqueSample(query.CandidateInstanceID(), query.CandidateInstanceContributionToHitGroupIndex() +
                             query.CandidateGeometryIndex(), query.CandidatePrimitiveIndex(),
                             query.CandidateTriangleBarycentrics()))
                query.CommitNonOpaqueTriangleHit();
        }
        if (query.CommittedStatus() == COMMITTED_NOTHING) return miss;
        uint id = query.CommittedInstanceID();
        uint flags = draws[id].flags.y;
        if (!step) {
            if (!(flags & Transmissive)) return miss;
            // Do not shine through an upstream roof outside the region.
            path.weight = visibility(source, sun, frame.traceSettings.y) * cloudShadow(source);
            if (!any(path.weight > .0001)) return miss;
        }
        float t = query.CommittedRayT();
        if (step) {
            variance += t * (2 * covariance + t * angle2);
            covariance += t * angle2;
        }
        if (path.media.x)
            path.weight *= remainingLight(finishes[path.media.x - 1].absorption, t);
        uint instance = query.CommittedInstanceContributionToHitGroupIndex() + query.CommittedGeometryIndex();
        bool front = query.CommittedTriangleFrontFace();
        HitSurface hit = readHit(id, instance, query.CommittedPrimitiveIndex(), query.CommittedTriangleBarycentrics(),
                                 -path.dir, path.origin + path.dir * t, pitch);
        if (!(flags & Transmissive)) {
            if ((flags & (ReceiveShadow | Unlit)) != ReceiveShadow ||
                distance(hit.p, frame.focusRegion.xyz) > radius) return miss;
            Photon result;
            result.p = hit.p;
            result.face = hit.face;
            result.power = path.weight;
            result.receiver = id + 1;
            result.variance = variance;
            return result;
        }
        if (front || !(flags & VolumeBoundary)) {
            path.weight *= saturate(hit.base) * (1 - hit.metal) * hit.finish.transmission * (1 - hit.coatWeight);
            if (!any(path.weight > .0001)) return miss;
        }
        float before = mediumIOR(path.media.x);
        crossInterface(path, hit.p, hit.face, hit.n, draws[id].finish, front);
        float after = (flags & VolumeBoundary) ? mediumIOR(path.media.x) : finishes[draws[id].finish - 1].brush.w;
        // Use the central width of the GGX lobe. Keep a polished pane
        // sharp even though the BRDF enforces a minimum highlight width.
        float slope = max(0, hit.rough * hit.rough - .075 * .075);
        float scatter = min(.7, slope * abs(1 - before / after));
        angle2 += scatter * scatter;
    }
    return miss;
}
[numthreads(8, 8, 1)]
void PhotonsCS(uint3 cell : SV_DispatchThreadID) {
    Photon hit = emitPhoton(cell.xy);
    // All lanes reach the quad shuffles, even if the ray missed. The 2x2
    // footprint gives an estimate of spreading at the actual receiver.
    float3 dx = hit.p - QuadReadAcrossX(hit.p);
    float3 dy = hit.p - QuadReadAcrossY(hit.p);
    bool sameX = QuadReadAcrossX(hit.receiver) == hit.receiver;
    bool sameY = QuadReadAcrossY(hit.receiver) == hit.receiver;
    if (!hit.receiver) return;
    float h = 4 * frame.focusRegion.w / frame.photons.z;
    float stride2 = max(sameX ? dot(dx, dx) : 0, sameY ? dot(dy, dy) : 0);
    float angular = 2.4 * hit.variance / (h * h);
    float spatial = min(64, stride2 / (h * h));
    // Quadratic deposition + linear filtering has variance 5h^2/12.
    // Interpolate adjacent octaves in variance, not in brightness.
    float scale2 = clamp(max(1 + angular, spatial), 1, 4096);
    uint level = min(FluxLevels - 2, uint(.5 * log2(scale2)));
    float mix = saturate((scale2 / float(1u << (2 * level)) - 1) / 3);
    FluxChart chart = fluxChart(hit.p, hit.face);
    uint mask = 1u << level;
    if (mix < 1) distribute(fluxLevel(chart, level), hit.power * (1 - mix));
    if (mix > .0001) {
        distribute(fluxLevel(chart, level + 1), hit.power * mix);
        mask |= 2u << level;
    }
    uint levels = WaveActiveBitOr(mask);
    if (WaveIsFirstLane()) field.InterlockedOr(fluxMaskOffset(), levels);
}
