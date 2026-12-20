StructuredBuffer<ProbeData> probes : register(t5);
#include "sheen.hlsli"

float3 sampleProbe(ProbeData room, float3 dir, float rough) {
    TextureCube<float4> cube = ResourceDescriptorHeap[NonUniformResourceIndex(uint(room.mapInfo.x))];
    return cube.SampleLevel(linearClamp, dir, room.info.y * rough).rgb * room.info.x;
}
float3 diffuseProbe(ProbeData p, float3 n) {
    float3 l = p.sh[0].xyz + p.sh[1].xyz * n.y + p.sh[2].xyz * n.z + p.sh[3].xyz * n.x;
    l += p.sh[4].xyz * (n.x * n.y) + p.sh[5].xyz * (n.y * n.z) + p.sh[6].xyz * (3.0 * n.z * n.z - 1.0);
    l += p.sh[7].xyz * (n.z * n.x) + p.sh[8].xyz * (n.x * n.x - n.y * n.y);
    return max(l, 0) * p.info.x;
}
float3 environmentSky(float3 ray, float3 base) {
    if (!frame.probes.x) return base;
    ProbeData p = probes[0];
    if (p.mapInfo.y == 0) return base;
    return lerp(base, sampleProbe(p, mul((float3x3)p.local, ray), 0), p.mapInfo.y);
}
float3 probeLight(float3 world, float3 n, float3 v, float3 r, float3 f0, float3 diffuse, float rough, float3 fallback, float4 field,
                  inout float3 specular, inout float3 gain, SheenResponse fiber) {
    if (!frame.probes.y) return fallback;
    Texture2D<float2> dfg = ResourceDescriptorHeap[frame.probes.z];
    float2 lut = dfg.SampleLevel(linearClamp, float2(saturate(dot(n, v)), rough), 0);
    float3 spec = f0 * lut.x + lut.y;
    float lost = max(0.0, 1.0 - lut.x - lut.y);
    float3 average = f0 + (1.0 - f0) / 21.0;
    float3 multiple = lost * spec * average / max(.001, 1.0 - lost * average);
    float3 matte = diffuse * max(0, 1 - spec - multiple) + multiple;
    float3 total = 0, glossy = 0;
    float weight = 0, priority = 0;
    uint matched = 0;
    [loop]
    for (uint i = frame.probes.x; i < frame.probes.y; ++i) {
        ProbeData room = probes[i];
        float3 p = mul(room.local, float4(world, 1)).xyz;
        float3 delta = room.halfFade.xyz - abs(p);
        float gap = min(delta.x, min(delta.y, delta.z));
        if (gap < 0) continue;
        float w = room.halfFade.w > 0 ? smoothstep(0, room.halfFade.w, gap) : 1;
        if (matched && priority != room.info.w) w *= 1 - weight;
        if (w <= 0) continue;
        float3 dir = mul((float3x3)room.local, r);
        if (room.info.z > 0) {
            float3 d = (room.halfFade.xyz - p * sign(dir)) / max(abs(dir), .000001);
            float3 hit = p + dir * min(d.x, min(d.y, d.z));
            if (dot(hit, hit) >= 1e-12) dir = hit;
        }
        float3 reflection = sampleProbe(room, dir, rough) * spec;
        float3 face = mul((float3x3)room.local, n);
        float3 irradiance = diffuseProbe(room, face);
        total += clothProbe(room,face,fiber,field,lerp(irradiance, field.rgb, field.a) * matte + reflection) * w;
        glossy += reflection * w;
        weight += w;
        priority = room.info.w;
        if (++matched == 2) break;
    }
    if (weight >= 1.0) {
        specular = glossy / weight;
        gain = spec;
        return total / weight;
    }
    if (frame.probes.x) {
        ProbeData sky = probes[0];
        specular = sampleProbe(sky, mul((float3x3)sky.local, r), rough) * spec;
        gain = spec;
        float3 face = mul((float3x3)sky.local, n);
        fallback = clothProbe(sky,face,fiber,field,lerp(diffuseProbe(sky,face),field.rgb,field.a)*matte+specular);
    }
    specular = glossy + specular * (1.0 - weight);
    gain = lerp(gain, spec, weight);
    return total + fallback * (1.0 - weight);
}
