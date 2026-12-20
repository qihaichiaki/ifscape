#include "objects.hlsli"
#include "vertex.hlsli"
#include "lighting.hlsli"
#include "material.hlsli"
#include "normal.hlsli"
#include "reflector.hlsli"
#include "rays.hlsli"
#include "hit.hlsli"
#include "fullscreen.hlsli"

float4 ReflectionFilterPS(ScreenVertex i) : SV_Target {
    return reflectionLine(int2(i.pos.xy), false);
}

float3 reflectedLight(HitSurface hit, float3 v) {
    if (hit.flags & Unlit) return hit.base + hit.emission;
    bool receive = (hit.flags & ReceiveShadow) != 0;
    float3 n = hit.n;
    float3 diffuse = hit.base * (1 - hit.metal);
    float3 f0 = lerp(.04,hit.base,hit.metal);
    float3 origin = offsetSurface(hit.p,hit.face,0,0);
    float3 sun = frame.sunDir.xyz;
    float3 direct = frame.sunLight.rgb * lighting(n,v,sun,diffuse,f0,hit.rough);
    if (receive && frame.sunLight.w > 0 && any(direct > 0))
        direct *= visibility(origin,sun,frame.traceSettings.y);
    // A hit may be outside the camera frustum. In that case the primary
    // tile masks cannot describe the set of local lights at the hit.
    float4 clip = mul(frame.vp,float4(hit.p,1));
    float depth = frame.ground.w ? lerp(frame.lens.y,frame.lens.x,clip.z) : clip.w;
    bool visible = clip.z >= 0 && all(abs(clip.xyz) <= clip.w);
    float2 pixel = (clip.xy/max(clip.w,.00001)*float2(.5,-.5)+.5)*frame.screen.xy;
    uint3 cells = lightCells(pixel+frame.raster.xy,depth);
    [loop]
    for (uint word=0; word<frame.lightGrid.z; ++word) {
        uint mask = visible ? lightBits(cells,word) : 0xffffffffu >> (32-min(32u,frame.counts.z-32*word));
        [loop]
        while (mask) {
            uint k = word*32 + firstbitlow(mask);
            mask &= mask-1;
            float3 l;
            float3 energy = localRadiance(lights[k],hit.p,l);
            if (dot(n,l)<=0 || !any(energy>0)) continue;
            energy *= cookieFilter(lights[k],hit.p,hit.dx,hit.dy);
            if (receive && lights[k].volume.x>0 && any(energy>0))
                energy *= visibility(origin,l,distance(origin,lights[k].origin.xyz));
            direct += lighting(n,v,l,diffuse,f0,hit.rough)*energy;
        }
    }
    float3 specular,gain;
    float3 indirect = environmentLight(hit.p,n,v,diffuse,f0,hit.rough,specular,gain);
    return hit.emission + indirect*hit.occlusion + direct;
}
float4 traceIncident(float3 start, float3 dir, float width, float cone) {
    RayDesc ray;
    ray.Origin = start;
    ray.Direction = dir;
    ray.TMin = .00012;
    ray.TMax = max(.0002,frame.reflection.y);
    RayQuery<RAY_FLAG_CULL_BACK_FACING_TRIANGLES | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
    query.TraceRayInline(geometryScene,RAY_FLAG_NONE,2,ray);
    while (query.Proceed()) {
        if (opaqueSample(query.CandidateInstanceID(),query.CandidateInstanceContributionToHitGroupIndex(),
                         query.CandidatePrimitiveIndex(),query.CandidateTriangleBarycentrics()))
            query.CommitNonOpaqueTriangleHit();
    }
    if (query.CommittedStatus()==COMMITTED_NOTHING) return 0;
    float t = query.CommittedRayT();
    HitSurface hit = readHit(query.CommittedInstanceID(),query.CommittedInstanceContributionToHitGroupIndex(),
                             query.CommittedPrimitiveIndex(),query.CommittedTriangleBarycentrics(),-dir,
                             start+dir*t,width+cone*t);
    float3 light = reflectedLight(hit,-dir);
    return float4(fogFrom(clamp(light,0,128),dir,t,start.y),min(65504,t));
}
struct Reflection {
    float4 color : SV_Target0;
    float4 receiver : SV_Target1;
};
[earlydepthstencil]
Reflection ReflectionsPS(Vertex i, bool incoming : SV_IsFrontFace) {
    DrawData item = draws[drawId];
    if (item.flags.y & Unlit || max(frame.reflection.x,item.properties.w)<=0) discard;
    bool front = incoming != ((item.flags.y & Flipped) != 0);
    if (!front && !(item.flags.y & TwoSided)) discard;
    coverage(i,item);
    MaterialPoint surface = surfaceAt(i,item,front);
    float rough = surface.rough;
    float3 dx = ddx(i.world), dy = ddy(i.world);
    if (reflectionAmount(item,rough)<=0) discard;
    float3 v = eyeVector(i.world);
    float3 n = surface.n;
    float3 dir = reflect(-v,n);
    float3 start = offsetSurface(i.world,n,dx,dy);
    float depth = frame.ground.w ? lerp(frame.lens.y,frame.lens.x,i.clip.z) : dot(frame.vp[3],float4(i.world,1));
    float spread = 2 * frame.screen.w / max(.001,length(frame.vp[1].xyz));
    float width = spread*(frame.ground.w ? 1 : depth);
    float cone = (frame.ground.w ? 0 : spread) + .18*rough*rough;
    Reflection result;
    result.receiver = float4(encodeNormal(n),min(65504,depth),rough);
    result.color = traceIncident(start,dir,width,cone);
    return result;
}
