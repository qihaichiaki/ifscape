#include "objects.hlsli"
#include "vertex.hlsli"
#include "lighting.hlsli"
#include "material.hlsli"
#include "normal.hlsli"
#ifdef IFSCAPE_RAYS
#include "rays.hlsli"
#endif

struct SurfaceOutput {
    float4 color : SV_Target0;
#ifdef IFSCAPE_MOTION
    float4 motion : SV_Target1;
#endif
};
// Reject hidden fragments before invoking costly inline ray queries.
bool opaqueFace(Vertex i, bool incoming) {
    DrawData item = draws[drawId];
    bool front = incoming != ((item.flags.y & Flipped) != 0);
    if (!front && !(item.flags.y & TwoSided)) discard;
    coverage(i, item);
    if (item.properties.x > 0 && !(item.flags.y & Terrain) &&
        i.color.a * surfaceMap(item.maps.x, i.uv).a < item.properties.x) discard;
    return front;
}
void DepthPS(Vertex i, bool incoming : SV_IsFrontFace) {
    opaqueFace(i, incoming);
}
float4 NormalsPS(Vertex i, bool incoming : SV_IsFrontFace) : SV_Target {
    float3 flat = cross(ddx(i.world), ddy(i.world));
    bool front = opaqueFace(i, incoming);
    if (draws[drawId].flags.y & Unlit) return 0;
    float3 n = normalize(front ? i.normal : -i.normal);
    float len = dot(flat,flat);
    flat = len > 1e-26 ? flat*rsqrt(len) : n;
    if (dot(flat,n) < 0) flat = -flat;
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
    DrawData item = draws[drawId];
    bool front = incoming != ((item.flags.y & Flipped) != 0);
    if (!front && !(item.flags.y & TwoSided)) discard;
    coverage(i, item);
    float3 base, orm, bump;
    float alpha = i.color.a;
    if (item.flags.y & Terrain) readGround(item, i.uv, base, orm, bump);
    else {
        float4 texel = surfaceMap(item.maps.x, i.uv);
        base = linearColor(texel.rgb);
        alpha *= texel.a;
        bump = surfaceMap(item.maps.z, i.uv).rgb;
        orm = float3(surfaceMap(item.flags.x, i.uv).r, surfaceMap(item.maps.y, i.uv).gb);
    }
    if (alpha < item.properties.x) discard;
    base *= i.color.rgb;
    float3 n = mappedNormal(i, bump, item.maps.z ? item.pbr.z : 0, front);
    if (!front) n = -n;
    float3 v = normalize(frame.eyeTime.xyz - i.world);
    if (item.properties.z > 0 && dot(n, v) < 0) n = -n;
    float metal = saturate(item.pbr.x * orm.b);
    float rough = clamp(item.pbr.y * orm.g, .075, 1.0);
    float3 dx = ddx(n), dy = ddy(n);
    rough = sqrt(min(1.0, rough * rough + min(.12, .18 * (dot(dx, dx) + dot(dy, dy)))));
    float3 f0 = lerp(.04, base, metal);
    float3 diffuse = base * (1 - metal);
    float3 sun = frame.sunDir.xyz;
    float3 direct = lighting(n, v, sun, diffuse, f0, rough);
    if (item.properties.z > 0) {
        float side = saturate(.32 - .68 * dot(n, sun));
        float forward = pow(saturate(dot(v, -sun)), 4);
        direct += diffuse * item.properties.z * side * (.23 + .52 * forward);
    }
    direct *= frame.sunLight.rgb;
    float3 worldDx = ddx(i.world), worldDy = ddy(i.world);
#ifdef IFSCAPE_RAYS
    bool receive = (item.flags.y & (ReceiveShadow | Unlit)) == ReceiveShadow;
    float3 origin = offsetSurface(i.world, n, worldDx, worldDy);
    if (receive && frame.sunLight.w > 0 && any(direct > 0))
        direct *= diskVisibility(origin, sun, frame.traceSettings.y,
                                 .02 * frame.sunDir.w * frame.traceSettings.x, i.clip.xy, 0);
#endif
    float eyeDepth = frame.ground.w ? lerp(frame.lens.y, frame.lens.x, i.clip.z)
                                    : dot(frame.vp[3], float4(i.world, 1));
    uint3 cells = lightCells(i.clip.xy, eyeDepth);
    [loop]
    for (uint word = 0; word < frame.lightGrid.z; ++word) {
        uint mask = lightBits(cells, word);
        [loop]
        while (mask) {
            uint k = 32 * word + firstbitlow(mask);
            mask &= mask - 1;
            float3 l;
            float3 energy = localRadiance(lights[k], i.world, l);
            if (dot(n, l) > 0 && any(energy > 0)) {
                energy *= cookieFilter(lights[k], i.world, worldDx, worldDy);
#ifdef IFSCAPE_RAYS
                if (receive && lights[k].volume.x > 0 && any(energy > 0)) {
                    float reach = distance(origin, lights[k].origin.xyz);
                    float radius = lights[k].cookieU.w;
                    energy *= diskVisibility(origin, l, reach, radius / max(.001, reach), i.clip.xy, k + 1);
                }
#endif
                direct += lighting(n, v, l, diffuse, f0, rough) * energy;
            }
        }
    }
    float3 ambient = lerp(frame.ground.rgb * .32, frame.ambient.rgb * .8, .5 + .5 * n.y);
    float3 f = lerp(f0, max(1.0 - rough, f0), fresnelWeight(dot(n, v)));
    float3 gain = f * (1.0 - .67 * rough);
    float3 specular = skyProbe(reflect(-v, n)) * gain;
    float3 indirect = ambient * diffuse * (1.0 - f * .75) + specular;
    indirect = probeLight(i.world, n, v, f0, diffuse, rough, indirect, specular, gain);
    float occlusion = lerp(1, orm.r, item.pbr.w);
    if (frame.contact.z && !(item.flags.y & Transparent)) {
        Texture2D<float> ambientMask = ResourceDescriptorHeap[frame.contact.z];
        float obscured = ambientMask[uint2(i.clip.xy)] * frame.mistTint.w;
        occlusion *= 1 - saturate(obscured);
    }
    float3 color = (item.flags.y & Unlit) ? base : direct + indirect * occlusion;
    color += (item.emission.rgb + i.tint.rgb * item.emission.w) * linearColor(surfaceMap(item.maps.w, i.uv).rgb);
    color = fog(clamp(color, 0, 128), -v, distance(frame.eyeTime.xyz, i.world));
    SurfaceOutput result;
    result.color = float4(color, (item.flags.y & Transparent) ? alpha : 1.0);
#ifdef IFSCAPE_MOTION
    result.motion = velocity(i, eyeDepth);
#endif
    return result;
}
