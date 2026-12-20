#include "objects.hlsli"
#include "lighting.hlsli"
#include "fullscreen.hlsli"
#include "normal.hlsli"
#include "rays.hlsli"

float3 surfaceAt(int2 pixel, float depth) {
    float2 local = pixel + .5 - frame.raster.xy - frame.raster.zw;
    float2 xy = local*frame.screen.zw*float2(2,-2)+float2(-1,1);
    float4 p = mul(frame.inverseVP, float4(xy, depth, 1));
    return p.xyz/p.w;
}
float contact(float3 p, float3 l, float radius) {
    RayDesc ray;
    ray.Origin = p;
    ray.Direction = l;
    ray.TMin = min(.00012, .25 * radius);
    ray.TMax = radius;
    RayQuery<RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> hits;
    hits.TraceRayInline(geometryScene, RAY_FLAG_NONE, 1, ray);
    while (hits.Proceed()) {
        if (opaqueSample(hits.CandidateInstanceID(), hits.CandidateInstanceContributionToHitGroupIndex() + hits.CandidateGeometryIndex(),
                         hits.CandidatePrimitiveIndex(), hits.CandidateTriangleBarycentrics()))
            hits.CommitNonOpaqueTriangleHit();
    }
    if (hits.CommittedStatus() == COMMITTED_NOTHING) return 0;
    float t = hits.CommittedRayT() / radius;
    return 1 - smoothstep(.03, 1, t);
}
float AmbientPS(ScreenVertex i) : SV_Target {
    Texture2D<float4> normals = ResourceDescriptorHeap[frame.contact.y];
    Texture2D<float> depth = ResourceDescriptorHeap[frame.contact.x];
    int2 pixel = int2(i.pos.xy);
    float4 surface = normals[pixel];
    if (surface.x == 0) return 0;
    float3 p = surfaceAt(pixel, depth[pixel]);
    float3 n = decodeNormal(surface.xy), face = surface.z == 0 ? n : decodeNormal(surface.zw);
    p = offsetSurface(p,face,0,0,surface.z == 0 ? decodeError(surface.w) : 0);
    float3 u = normalize(cross(abs(n.y) < .97 ? float3(0,1,0) : float3(0,0,1), n));
    float3 v = cross(n, u);
    // Neighbouring pixels and successive frames sample different sectors
    // of the cosine-weighted hemisphere. Single shots have no temporal help.
    bool moving = frame.previousWind.w > 1;
    float2 phase = frac(pixel.x*float2(.7548777,.437119) + pixel.y*float2(.5698403,.186691) +
                       (moving ? frame.lens.w*float2(.381966,.692021) : 0));
    uint samples = frame.rayBudget.y;
    float obscured = 0;
    [loop]
    for (uint k = 0; k < samples; ++k) {
        float azimuth = 6.2831853 * (phase.x + k*.61803399);
        float r2 = (k + phase.y) / samples;
        float3 ray = sqrt(1-r2)*n + sqrt(r2)*(u*cos(azimuth) + v*sin(azimuth));
        if (dot(ray,face) > 0)
            obscured += contact(p,ray,frame.traceSettings.z);
    }
    return obscured/samples;
}

cbuffer Direction : register(b1) {
    uint vertical;
};
float SmoothPS(ScreenVertex i) : SV_Target {
    Texture2D<float4> normals = ResourceDescriptorHeap[frame.contact.y];
    Texture2D<float> depth = ResourceDescriptorHeap[frame.contact.x];
    Texture2D<float> signal = ResourceDescriptorHeap[vertical ? frame.contact.w : frame.contact.z];
    int2 pixel = int2(i.pos.xy);
    float4 surface = normals[pixel];
    if (surface.x == 0) return 0;
    float z = depth[pixel];
    float3 p = surfaceAt(pixel, z);
    float3 n = decodeNormal(surface.xy);
    float3 face = surface.z == 0 ? n : decodeNormal(surface.zw);
    float eyeDepth = frame.ground.w ? 1 : dot(frame.vp[3],float4(p,1));
    float footprint = 2 * frame.screen.w * eyeDepth / max(.001,length(frame.vp[1].xyz));
    float scale = 1 / max(.0002,footprint*.65);
    float weight = 1;
    float sum = signal[pixel];
    int2 axis = vertical ? int2(0,1) : int2(1,0);
    int2 low = int2(frame.raster.xy), high = low+int2(frame.screen.xy)-1;
    [unroll]
    for (int step=-4; step<=4; ++step) {
        if (step==0) continue;
        int2 q = clamp(pixel+axis*step,low,high);
        float4 sample = normals[q];
        float3 dir = decodeNormal(sample.xy);
        float3 delta = surfaceAt(q,depth[q]) - p;
        // World-space distance to the center plane keeps grazing floors
        // connected while rejecting the wall immediately behind a prop.
        float tilt = 1 - saturate(dot(n,dir));
        float error = dot(delta,face)*scale;
        float w = sample.x > 0 ? exp2(-.109*step*step - tilt*32 - error*error) : 0;
        weight += w;
        sum += w * signal[q];
    }
    return sum/weight;
}
