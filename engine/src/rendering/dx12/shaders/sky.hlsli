float hash(float3 p) {
    p = frac(p * float3(.1031, .1030, .0973));
    p += dot(p, p.yxz + 31.13);
    return frac((p.x + p.y) * p.z);
}
float dust(float3 p) {
    float n = hash(floor(p));
    float d = length(frac(p) - .5);
    return smoothstep(.978, 1.0, n) * (1.0 - smoothstep(.05, .33, d));
}
float noise(float3 p) {
    float3 u = frac(p);
    float3 i = floor(p);
    u = u * u * (3 - 2 * u);
    float2 a = lerp(float2(hash(i), hash(i + float3(0, 0, 1))),
                    float2(hash(i + float3(1, 0, 0)), hash(i + float3(1, 0, 1))), u.x);
    float2 b = lerp(float2(hash(i + float3(0, 1, 0)), hash(i + float3(0, 1, 1))),
                    float2(hash(i + float3(1, 1, 0)), hash(i + 1)), u.x);
    float2 v = lerp(a, b, u.y);
    return lerp(v.x, v.y, u.z);
}
float turbulent(float3 p) {
    return .54 * noise(p) + .28 * noise(p * 2.26 + 1.81) + .13 * noise(p * 4.16 - 3.65) +
           .05 * noise(p * 9.38);
}
float3 stellar(float3 ray) {
    float p = turbulent(ray * 6);
    float q = turbulent(ray * 23 + p);
    float h = dot(ray, float3(-.32, 1, .18)) - .16 + (p - .5) * .34 + (q - .5) * .086;
    float belt = exp(-h * h * 42);
    float knots = smoothstep(.31, .73, p * .6 + q * .4);
    float split = exp(-h * h * 392) * smoothstep(.25, .62, q);
    float3 tint = lerp(float3(.031, .14, .38), float3(.34, .082, .32), smoothstep(-.09, .09, h + q * .12));
    float sparkle = .22 * dust(604 * ray) + .35 * dust(317 * ray + .37);
    return (tint * knots + float3(.75, .81, 1) * (sparkle + .045 * knots * knots)) * belt * (1 - .83 * split);
}
float3 skySample(float3 ray, bool solarDisc, float footprint, float vertical) {
    float3 sky = airLight(ray);
    if (!frame.airLUT.x) sky = lerp(sky, frame.ground.rgb, .84 * smoothstep(0.0, .95, -ray.y));
    else if (abs(ray.y-frame.airView.y)<vertical*.5) {
        float fraction = saturate(.5+(ray.y-frame.airView.y)/vertical);
        float azimuth = airAzimuth(ray);
        float3 low = airUnitSky(frame.airView.y-max(1e-7,.5*vertical*(1-fraction)),azimuth);
        float3 high = airUnitSky(frame.airView.y+.5*vertical*fraction,azimuth);
        sky = frame.sunLight.rgb*lerp(low,high,fraction);
    }
    if (frame.clouds.w > 0)
        sky += frame.clouds.w * (dust(ray * 199) + .53 * dust(ray * 378)) * smoothstep(.045, .3, ray.y);
    if (frame.night.y > 0) sky += frame.night.y * stellar(ray) * smoothstep(.015, .21, ray.y);
    if (frame.night.z > 0) {
        float t = frame.eyeTime.w * .064;
        float h = ray.y - .15 - (turbulent(float3(ray.xz * 3.0, t * .3)) - .4) * .3;
        float rays = noise(float3(ray.xz * 82, t)) * .3 + turbulent(float3(ray.xz * 13, t + h)) * .7;
        float3 tint = lerp(float3(.011, .95, .61), float3(.34, .08, .87), smoothstep(.025, .195, h));
        sky += frame.night.z * tint * smoothstep(.28, .78, rays) * smoothstep(-.02, .032, h) * exp(-max(0, h) * 9);
    }
    float radius = solarRadius();
    float3 delta = (ray - frame.sunDir.xyz) / radius;
    float disc = length(delta);
    float feather = frame.airLUT.x ? max(.02,.58*footprint/radius) : .037;
    if (solarDisc && disc < 1.01+feather) {
        float3 body = sky + frame.sunLight.rgb * 2;
        if(frame.airLUT.x) {
            // Use the per-ray visibility here. Multiplying by the
            // disc-average visibility again would dim the visible crescent.
            float3 irradiance=frame.sunLight.rgb*solarTransmission(frame.airView.x,ray.y);
            float visible=saturate(.5+(ray.y-frame.airView.y)/max(1e-7,vertical));
            body=sky+visible*min(128,irradiance/(Pi*radius*radius));
        }
        if (frame.night.x > 0) {
            float nz = sqrt(saturate(1 - dot(delta, delta)));
            float3 p = delta - frame.sunDir.xyz * nz;
            float land = turbulent(p * 6) * .76 + noise(p * 29) * .24;
            float3 moon = (float3(.16, .29, .52) + frame.sunLight.rgb * .48) *
                (.83 + .86 * smoothstep(.38, .63, land) + .26 * noise(p * 42)) * (.69 + .31 * nz);
            body = lerp(body, moon, frame.night.x);
        }
        sky = lerp(body, sky, smoothstep(1.001-feather,1.001+feather,disc));
    }
    return environmentSky(ray, sky);
}
float3 skyRadiance(float3 ray,bool solarDisc) {
    return skySample(ray,solarDisc,0,0);
}
static const float mirrorPad = 1.48;
float3 cloudLayer(float3 sky, uint slot, float2 uv, float weight) {
    if (!slot) return sky;
    Texture2D<float4> layer = ResourceDescriptorHeap[slot];
    uint width, height;
    layer.GetDimensions(width, height);
    float2 texel = .26 / float2(width, height);
    float4 veil = layer.SampleLevel(linearClamp, uv+texel, 0)
                + layer.SampleLevel(linearClamp, uv-texel, 0)
                + layer.SampleLevel(linearClamp, uv+float2(texel.x,-texel.y), 0)
                + layer.SampleLevel(linearClamp, uv+float2(-texel.x,texel.y), 0);
    veil *= .25;
    return sky + (veil.rgb - sky * veil.a) * weight;
}
float3 waterSky(float3 ray) {
    float3 sky = skyRadiance(ray,false);
    if (!frame.weather.z) return sky;
    float4 q = mul(frame.vp, float4(ray*float3(1,-1,1),0));
    if (q.w<=.0001 && !frame.ground.w) return sky;
    float2 at = frame.ground.w ? 0 : q.xy/(mirrorPad*q.w);
    return cloudLayer(sky,frame.weather.z,at*float2(.5,-.5)+.5,
                      1-smoothstep(.91,1,max(abs(at.x),abs(at.y))));
}
