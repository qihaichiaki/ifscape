#include "objects.hlsli"
#include "vertex.hlsli"
#include "lighting.hlsli"
#include "material.hlsli"
#include "normal.hlsli"
#include "reflector.hlsli"
#define IFSCAPE_RECEIVER
#include "rays.hlsli"
#include "hit.hlsli"
#include "fullscreen.hlsli"

float4 ReflectionFilterPS(ScreenVertex i) : SV_Target {
    return incidentLine(int2(i.pos.xy), false, false);
}
float4 RefractionFilterPS(ScreenVertex i) : SV_Target {
    return incidentLine(int2(i.pos.xy), false, true);
}

#include "sky.hlsli"
#include "radiance.hlsli"
float4 traceIncident(float3 start, float3 dir, float width, float cone) {
    float4 light = traceScene(start,dir,width,cone,frame.reflection.y);
    if (light.a <= 0) return 0;
    return float4(fogFrom(light.rgb,dir,light.a,start.y),min(65504,light.a));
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
    float3 v = eyeVector(i.world);
    float3 n = surface.n;
    Finish finish = surface.finish;
    float3 f0 = lerp(finish.dielectric,surface.base,saturate(item.pbr.x*surface.orm.b));
    if (topRay(finish,topWeight(finish,v),f0,rough)) {
        n = finish.coatN;
        rough = finish.rough;
    } else n = brushedNormal(finish,n,v,rough);
    if (reflectionAmount(item,rough)<=0) discard;
    float3 dir = reflect(-v,n);
    float3 start = offsetReceiver(i.world,n,dx,dy);
    float depth = frame.ground.w ? lerp(frame.lens.y,frame.lens.x,i.clip.z) : dot(frame.vp[3],float4(i.world,1));
    float spread = 2 * frame.screen.w / max(.001,length(frame.vp[1].xyz));
    float width = spread*(frame.ground.w ? 1 : depth);
    float cone = (frame.ground.w ? 0 : spread) + .18*rough*rough;
    Reflection result;
    result.receiver = float4(encodeNormal(n),min(65504,depth),rough);
    result.color = traceIncident(start,dir,width,cone);
    return result;
}

[earlydepthstencil]
Reflection RefractionsPS(Vertex i, bool incoming : SV_IsFrontFace) {
    DrawData item = draws[drawId];
    if (!(item.flags.y & Transmissive)) discard;
    bool front = incoming != ((item.flags.y & Flipped) != 0);
    if (!front && !(item.flags.y & TwoSided)) discard;
    coverage(i,item);
    MaterialPoint surface = surfaceAt(i,item,front);
    float3 v = eyeVector(i.world);
    float3 n = surface.n;
    float3 area = cross(ddx(i.world),ddy(i.world));
    float3 face = dot(area,area)>1e-26 ? normalize(area) : normalize(i.normal);
    if (dot(face,v)<0) face = -face;
    if (surface.finish.transmission<=0 || item.pbr.x*surface.orm.b>=1) discard;
    float depth = frame.ground.w ? lerp(frame.lens.y,frame.lens.x,i.clip.z) : dot(frame.vp[3],float4(i.world,1));
    float spread = 2*frame.screen.w/max(.001,length(frame.vp[1].xyz));
    float width = spread*(frame.ground.w ? 1 : depth);
    FinishData m = finishes[item.finish-1];
    float rough = surface.rough * saturate(2*(m.brush.w-1));
    float cone = (frame.ground.w ? 0 : spread) + .18*max(0,rough*rough-.006);
    LightPath path = lightPath(i.world,-v,width,cone);
    if (!front && m.thickness>0) {
        path.media.x = item.finish;
        path.weight = remainingLight(m.absorption,frame.ground.w ? depth : distance(i.world,frame.eyeTime.xyz));
    }
    crossInterface(path,i.world,face,n,item.finish,front);
    Reflection result;
    result.receiver = float4(encodeNormal(n),min(65504,depth),rough);
    result.color = followLight(path,frame.lens.y,true);
    result.color.a = min(65504,result.color.a);
    return result;
}
