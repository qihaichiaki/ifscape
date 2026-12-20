#include "objects.hlsli"
#include "vertex.hlsli"
#include "lighting.hlsli"
#include "material.hlsli"
#include "normal.hlsli"
#include "reflector.hlsli"
#include "sky.hlsli"
#include "cloud_trace.hlsli"
#include "illustration.hlsli"
#ifdef IFSCAPE_RAYS
#define IFSCAPE_RECEIVER
#include "rays.hlsli"
#include "flux.hlsli"
#endif

struct SurfaceOutput {
#ifdef IFSCAPE_SURFACES
    uint2 source : SV_Target0;
    float2 depth : SV_Target1;
    float4 baseMetal : SV_Target2;
    float4 normalRough : SV_Target3;
    float4 directVisibility : SV_Target4;
    float4 ambientVisibility : SV_Target5;
    float4 emissiveVisibility : SV_Target6;
    float2 uv : SV_Target7;
#else
    float4 color : SV_Target0;
#ifdef IFSCAPE_MOTION
    float4 motion : SV_Target1;
#endif
#endif
    uint mask : SV_Coverage;
};
// Give whole samples to each LOD first. Dither only the fractional
// remainder. The far surface receives the complement of the same mask,
// even on coplanar geometry. The depth prepass must agree bit for bit.
uint distribute(float weight, uint2 p, uint samples, inout bool fractional) {
    float scaled = weight * samples;
    float remainder = frac(scaled);
    fractional |= min(remainder, 1 - remainder) > .001;
    uint count = uint(scaled) + uint(remainder > threshold(p));
    uint first = (p.x + 3 * p.y) & (samples - 1);
    uint mask = (1u << count) - 1;
    return (mask << first) | (mask >> (samples - first));
}
uint surfaceMask(Vertex i, DrawData item, out bool fractional) {
    fractional = false;
    [branch]
    if (i.weight >= 1 && item.detail.x <= 0) return ~0u;
    uint samples = GetRenderTargetSampleCount();
    if (samples <= 1) {
        coverage(i, item);
        return ~0u;
    }
    uint2 p = uint2(i.clip.xy);
    uint mask = ~0u;
    if (i.weight < 1) {
        mask = distribute(abs(i.weight), p, samples, fractional);
        if (i.weight < 0) mask = ~mask;
    }
    if (item.detail.x > 0) {
        float v = smoothstep(.5, 1.0, distance(i.world, frame.eyeTime.xyz) / item.detail.x);
        mask &= distribute(v, p.yx + uint2(1, 0), samples, fractional);
    }
    mask &= (1u << samples) - 1;
    if (!mask) discard;
    return mask;
}
// Reject hidden fragments before invoking costly inline ray queries.
bool opaqueFace(Vertex i, bool incoming, out uint mask) {
    DrawData item = draws[drawId];
    bool front = incoming != ((item.flags.y & Flipped) != 0);
    if (!front && !(item.flags.y & TwoSided)) discard;
    bool fractional;
    mask = surfaceMask(i, item, fractional);
    if (item.properties.x > 0 && !(item.flags.y & Terrain) &&
        i.color.a * surfaceMap(item.maps.x, i.uv).a < item.properties.x) discard;
    return front;
}
uint DepthPS(Vertex i, bool incoming : SV_IsFrontFace) : SV_Coverage {
    uint mask;
    opaqueFace(i, incoming, mask);
    return mask;
}
float4 NormalsPS(Vertex i, bool incoming : SV_IsFrontFace) : SV_Target {
    float3 flat = cross(ddx(i.world), ddy(i.world));
    uint mask;
    bool front = opaqueFace(i, incoming, mask);
    if (draws[drawId].flags.y & Unlit) return 0;
    float3 n = normalize(front ? i.normal : -i.normal);
    float len = dot(flat,flat);
    flat = len > 1e-26 ? flat*rsqrt(len) : n;
    if (dot(flat,n) < 0) flat = -flat;
    if (surfaceError > 0)
        return float4(encodeNormal(n), 0, encodeError(projectedError(flat)));
    return float4(encodeNormal(n), encodeNormal(flat));
}
// Optically thin gauze leaves the focal plane behind it intact.
float FocusPS(Vertex i, bool incoming : SV_IsFrontFace) : SV_Target {
    DrawData item = draws[drawId];
    bool front = incoming != ((item.flags.y & Flipped) != 0);
    if (!front && !(item.flags.y & TwoSided)) discard;
    coverage(i, item);
    if (i.color.a * surfaceMap(item.maps.x, i.uv).a < max(.4,item.properties.x)) discard;
    return i.clip.z;
}
SurfaceOutput MeshPS(Vertex i, bool incoming : SV_IsFrontFace) {
#ifdef IFSCAPE_SURFACES
    i.clip.xy += float2(sampleOrigin);
#endif
    DrawData item = draws[drawId];
    bool front = incoming != ((item.flags.y & Flipped) != 0);
    if (!front && !(item.flags.y & TwoSided)) discard;
    SurfaceOutput result;
    bool fractional;
    result.mask = surfaceMask(i, item, fractional);
    MaterialPoint surface = surfaceAt(i,item,front);
    float3 n = surface.n, base = surface.base;
    float3 v = eyeVector(i.world);
    if (item.properties.z > 0 && dot(n, v) < 0) n = -n;
    float metal = surface.metal;
    float rough = surface.rough;
    Finish finish = surface.finish;
    float top = topWeight(finish,v);
    float3 f0 = lerp(finish.dielectric, base, metal);
    float3 diffuse = base * (1 - metal) * (1 - finish.transmission);
    float3 sun = frame.sunDir.xyz;
    float3 direct = layeredLight(finish,top,n,v,sun,diffuse,f0,rough);
    if (item.properties.z > 0) {
        float side = saturate(.32 - .68 * dot(n, sun));
        float forward = pow(saturate(dot(v, -sun)), 4);
        direct += diffuse * item.properties.z * side * (.23 + .52 * forward) * (1-top);
    }
    float cloud = cloudShadow(i.world);
    direct *= sunIrradiance(i.world.y) * cloud;
    float3 worldDx = ddx(i.world), worldDy = ddy(i.world);
    float visibility = -1;
#ifdef IFSCAPE_RAYS
    bool receive = (item.flags.y & (ReceiveShadow | Unlit)) == ReceiveShadow;
    float3 origin = offsetReceiver(i.world, n, worldDx, worldDy);
    float redirect = receive ? focusBlend(i.world) : 0;
    if (receive && frame.sunLight.w > 0 && (any(direct > 0) || (item.flags.y & Illustrated))) {
        float3 start = origin;
#ifndef IFSCAPE_BASIC
        if (item.flags.y & Illustrated) start += sun * finishes[item.finish - 1].accents.z;
#endif
        float3 lightFilter = diskVisibility(start, sun, frame.traceSettings.y,
                                    solarRadius() * frame.traceSettings.x, i.clip.xy, 0, redirect);
        visibility = dot(lightFilter,luma);
        direct *= lightFilter;
    }
    [branch]
    if (redirect > 0 && any(diffuse > 0)) {
        float3 geometric = normalize(cross(worldDx, worldDy));
        if (dot(geometric, n) < 0) geometric = -geometric;
        direct += focusedSun(i.world, geometric, redirect) * diffuse * (1 - f0) * ((1 - top) / Pi);
    }
#endif
    float eyeDepth = frame.ground.w ? lerp(frame.lens.y, frame.lens.x, i.clip.z)
                                    : dot(frame.vp[3], float4(i.world, 1));
    uint3 cells = lightCells(i.clip.xy, eyeDepth);
    float3 keyLight = direct;
    [loop]
    for (uint word = 0; word < frame.lightGrid.z; ++word) {
        uint mask = lightBits(cells, word);
        [loop]
        while (mask) {
            uint k = 32 * word + firstbitlow(mask);
            mask &= mask - 1;
            float3 l;
            float3 energy = localRadiance(lights[k], i.world, l);
            if ((dot(n, l)>0 || (top>0 && dot(finish.coatN,l)>0)) && any(energy > 0)) {
                energy *= cookieFilter(lights[k], i.world, worldDx, worldDy);
#ifdef IFSCAPE_RAYS
                if (receive && lights[k].volume.x > 0 && any(energy > 0)) {
                    float reach = distance(origin, lights[k].origin.xyz);
                    float radius = lights[k].cookieU.w;
                    energy *= diskVisibility(origin, l, reach, radius / max(.001, reach), i.clip.xy, k + 1);
                }
#endif
                direct += layeredLight(finish,top,n,v,l,diffuse,f0,rough) * energy;
            }
        }
    }
    float3 specular, gain;
    float3 face = normalize(front ? i.normal : -i.normal);
    float tracedRough;
    float3 indirect = layeredEnvironment(finish,top,i.world,n,face,v,diffuse,f0,rough,specular,gain,tracedRough);
    float3 transmitted = 0;
#ifdef IFSCAPE_RAYS
    float amount = reflectionAmount(item,tracedRough);
    if (amount > 0) {
        float4 sample = incidentLine(int2(i.clip.xy),true,false);
        indirect += amount * (sample.rgb * gain - sample.a * specular);
    }
#ifndef IFSCAPE_BASIC
    [branch]
    if (finish.transmission > 0 && frame.transmitted.x) {
        // The incident buffer is untinted on the camera side. Preserve
        // fine patterns on frosted panes by applying the tint after blur.
        float3 light = incidentLine(int2(i.clip.xy),true,true).rgb;
        transmitted = light * base * (1-metal) * finish.transmission * (1-top);
    }
#endif
#endif
    float occlusion = surface.occlusion;
    if (frame.contact.z && !(item.flags.y & Transparent)) {
        Texture2D<float> ambientMask = ResourceDescriptorHeap[frame.contact.z];
        float obscured = ambientMask[uint2(i.clip.xy)] * frame.mistTint.w;
        occlusion *= 1 - saturate(obscured);
    }
    float3 emission = surface.emission * (1-top);
#ifdef IFSCAPE_SURFACES
    float inputOcclusion = occlusion;
#endif
#ifndef IFSCAPE_BASIC
    [branch]
    if (item.flags.y & Illustrated) {
        Paint colorBands = illustrate(i, item, surface, n, v, eyeDepth,
                                      max(0, direct - keyLight), indirect, visibility, cloud, occlusion);
        direct = colorBands.direct;
        indirect = colorBands.ambient;
        occlusion = 1;
    }
#endif
#ifdef IFSCAPE_SURFACES
    bool unlit = (item.flags.y & Unlit) != 0;
    result.source = uint2(drawId + 1, i.placementId);
    // All 1-based projector IDs through 2^24 are exactly representable.
    result.depth = float2(i.clip.z,surface.decal);
    result.baseMetal = float4(base, metal);
    result.normalRough = float4(n, rough);
    result.directVisibility = float4(unlit ? 0 : direct, visibility);
    result.ambientVisibility = float4(unlit ? 0 : indirect * occlusion + transmitted, inputOcclusion);
    result.emissiveVisibility = float4(emission + (unlit ? base : 0), cloud);
    result.uv = i.uv;
#else
    float3 color = (item.flags.y & Unlit) ? base : direct + indirect * occlusion + transmitted;
    color += emission;
    color = fog(clamp(color, 0, 128), -v, distance(frame.eyeTime.xyz, i.world));
    color = cloudSurface(color, i.world, i.clip.xy);
    result.color = float4(color, (item.flags.y & Transparent) ? surface.alpha : 1.0);
#ifdef IFSCAPE_MOTION
    result.motion = velocity(i, eyeDepth);
    // Only the resolve reads this depth, which is strictly positive.
    if (fractional) result.motion.w = -result.motion.w;
#endif
#endif
    return result;
}
