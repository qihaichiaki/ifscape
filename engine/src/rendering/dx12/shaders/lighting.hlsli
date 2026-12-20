StructuredBuffer<SceneLight> lights : register(t4);
#include "lightLists.hlsli"
SamplerState linearClamp : register(s0);
SamplerState pointClamp : register(s1);
SamplerState tiled : register(s2);
static const float Pi = 3.14159265;
static const float3 luma = float3(.2126, .7152, .0722);
#include "air.hlsli"
#include "ibl.hlsli"
#include "field.hlsli"
float cloudShadow(float3 world) {
    if (frame.weather.w == 0) return 1;
    float2 at = world.xz - frame.sunDir.xz * (world.y / max(.065,frame.sunDir.y));
    float2 p = (at - frame.cloudMap.xy) / frame.cloudMap.z;
    Texture2D<float> shadows = ResourceDescriptorHeap[frame.weather.w];
    float opacity = shadows.SampleLevel(linearClamp, p*.5+.5, 0);
    float local = 1-smoothstep(.83,1,max(abs(p.x),abs(p.y)));
    float lower = 1-smoothstep(540,1290,world.y/frame.clouds.y);
    return 1 - .53 * opacity * local * lower;
}
float3 linearColor(float3 c) {
    return select(c <= 0.04045, c / 12.92, pow((c + .055) / 1.055, 2.4));
}
float3 airLight(float3 ray) {
    if (frame.airLUT.x) return airSky(ray);
    float altitude = max(ray.y, 0);
    float toward = saturate(dot(ray, frame.sunDir.xyz));
    float forward = pow(toward, 6);
    float3 horizon = frame.horizon.rgb;
    float3 sky = frame.sky.rgb;
    float3 anchor = lerp(horizon, lerp(sky, horizon, .40 + .60 * forward), saturate(frame.sky.w));
    float3 high = lerp(sky, sky * float3(.39, .55, .73), smoothstep(.21, .91, altitude));
    float3 color = lerp(anchor, high, 1 - exp(-altitude * 10.4));
    if (frame.cloudInk.w > 0) {
        float3 zenith = sky * float3(.36,.49,.87);
        float3 lower = lerp(horizon, sky * float3(.93,1.16,1.10), 1 - exp(-altitude * 8.2));
        float3 wash = lerp(lower, zenith, smoothstep(.10,.64,altitude));
        wash += forward * frame.sunLight.rgb * (.044 + .061*exp(-altitude*2));
        color = lerp(color, wash, frame.cloudInk.w);
    }
    float glare = .044 * pow(toward, 9) + .108 * pow(toward, 80) + .38 * pow(toward, 640);
    return color + frame.sunLight.rgb * glare;
}
float3 eyeVector(float3 p) {
    return frame.ground.w ? normalize(frame.vp[2].xyz) : normalize(frame.eyeTime.xyz-p);
}
float3 fogFrom(float3 color, float3 ray, float distanceToEye, float eyeHeight) {
    float depth = saturate((distanceToEye - frame.fogWind.x) / max(.001, frame.fogWind.y - frame.fogWind.x));
    float t = smoothstep(.045, 1.0, depth);
    if (frame.airLUT.x) {
        color = airPerspective(color,ray,distanceToEye);
    } else if (frame.sky.w > 0) {
        float3 boundary = airLight(ray);
        float forward = pow(saturate(dot(ray, frame.sunDir.xyz)), 8);
        float3 mist = lerp(frame.ambient.rgb * .27 + frame.sky.rgb * .13, boundary, .12 + .28 * forward);
        float air = 1.0 - exp(-depth * frame.sky.w * (.8 + .54 * forward));
        color = lerp(lerp(color, mist, air), lerp(mist, boundary, t * t), t);
    } else color = lerp(color, frame.horizon.rgb, t);
    if (frame.mist.x > 0) {
        float start = frame.mist.y - eyeHeight;
        float dh = distanceToEye * ray.y * frame.mist.z;
        float mass = abs(dh) < .001 ? 1.0 : (1.0 - exp2(clamp(-dh, -30, 30))) / (.693147 * dh);
        float extinction = frame.mist.x * exp2(clamp(start * frame.mist.z, -30, 30)) * mass;
        float forward = pow(saturate(dot(ray, frame.sunDir.xyz)), 8);
        float3 scatter = frame.mistTint.rgb + sunIrradiance(eyeHeight) * forward * frame.mist.w;
        color = lerp(scatter, color, exp(-extinction * distanceToEye));
    }
    return color;
}
float3 fog(float3 color, float3 ray, float distanceToEye) {
    return fogFrom(color,ray,distanceToEye,frame.eyeTime.y);
}
float fresnelWeight(float cosine) {
    float g = 1.0 - saturate(cosine);
    return g * g * g * g * g;
}
float3 lighting(float3 n, float3 v, float3 l, float3 diffuse, float3 f0, float rough) {
    float nl = saturate(dot(n,l));
    if (nl <= 0) return 0;
    float3 h = normalize(v + l);
    float nv = max(dot(n,v), .0001);
    float nh = saturate(dot(n,h));
    float3 f = lerp(f0, 1, fresnelWeight(dot(v,h)));
    float a = rough * rough;
    float a2 = a * a;
    float denom = nh * nh * (a2 - 1) + 1;
    float distribution = a2 / max(Pi * denom * denom, 1e-9);
    float lv = nl * sqrt(nv * nv * (1 - a2) + a2);
    float ll = nv * sqrt(nl * nl * (1 - a2) + a2);
    float smith = .5 / max(.0001, lv + ll);
    return ((1 - f) * diffuse / Pi + f * (distribution * smith)) * nl;
}
float3 localRadiance(SceneLight light, float3 world, out float3 l) {
    float3 delta = light.origin.xyz - world;
    float dd = dot(delta, delta);
    float t = saturate(dd / (light.origin.w * light.origin.w));
    float falloff = 1 - t * t;
    float strength = falloff * falloff / (.04 + dd);
    l = delta * rsqrt(max(dd, .00001));
    if (light.energy.w > -1)
        strength *= smoothstep(light.energy.w, max(light.energy.w + .00001, light.axis.w), dot(-l, light.axis.xyz));
    return light.energy.rgb * strength;
}
float3 skyProbe(float3 r) {
    float3 env = lerp(frame.ground.rgb * .48, frame.ambient.rgb, smoothstep(-.55, .65, r.y));
    return lerp(env, frame.horizon.rgb, .48 * exp(-abs(r.y) * 4.5));
}
float3 environmentLight(float3 p, float3 n, float3 face, float3 v, float3 dir, float3 diffuse, float3 f0, float rough,
                        out float3 specular, out float3 gain, float4 fiber) {
    float3 ambient = lerp(frame.ground.rgb * .32, frame.ambient.rgb * .8, .5 + .5 * n.y);
    if (frame.airLUT.x) ambient = airAmbient(n);
    float4 field = fieldDiffuse(p, n, face);
    ambient = lerp(ambient, field.rgb, field.a);
    float3 f = lerp(f0, max(1.0 - rough, f0), fresnelWeight(dot(n, v)));
    gain = f * (1.0 - .67 * rough);
    float3 reflection = skyProbe(dir);
    if (frame.airLUT.x) reflection=lerp(airSky(dir)*frame.airScale.w,ambient,rough*rough);
    specular = reflection * gain;
    float3 indirect = ambient * diffuse * (1.0 - f * .75) + specular;
    SheenResponse s = sheenResponse(fiber,n,v);
    [branch]
    if (any(fiber.rgb>0)) {
        float sky = .5*(s.first.y + n.y*s.first.w + s.axis.y*s.first.z);
        float3 light = frame.ground.rgb*(.32*(s.first.y-sky)) + frame.ambient.rgb*(.8*sky);
        if (frame.airLUT.x) light = airAmbient(n)*s.first.y;
        indirect = indirect*s.keep + s.color*lerp(light,field.rgb*s.first.y,field.a);
    }
    float3 lit = probeLight(p,n,v,dir,f0,diffuse,rough,indirect,field,specular,gain,s);
    specular *= s.keep;
    gain *= s.keep;
    return lit;
}
float3 cookieFilter(SceneLight light, float3 world, float3 dx, float3 dy) {
    if (light.volume.w <= 0) return 1;
    float3 local = world - light.origin.xyz;
    float depth = dot(local, light.axis.xyz);
    if (depth <= 0.0001) return 0;
    float2x3 basis = float2x3(light.cookieU.xyz, light.cookieV.xyz);
    float2 uv = mul(basis, local) / depth;
    // The cone loop may diverge per fragment. Differentiate the homogeneous
    // divide from precomputed world derivatives to preserve mip filtering.
    float2 du = (mul(basis, dx) - uv * dot(dx, light.axis.xyz)) / depth;
    float2 dv = (mul(basis, dy) - uv * dot(dy, light.axis.xyz)) / depth;
    Texture2D<float4> tex = ResourceDescriptorHeap[NonUniformResourceIndex(uint(light.volume.w))];
    float4 c = tex.SampleGrad(linearClamp, uv + .5, du, dv);
    return pow(max(0, c.rgb), 2.2) * c.a;
}
