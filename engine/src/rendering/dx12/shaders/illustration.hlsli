// Illustrated material response, evaluated before fog, temporal reconstruction and
// the display curve. Inputs are scene-linear. Colour maps are sRGB, masks are data.
#ifndef IFSCAPE_BASIC
float band(float lo, float halfWidth, float value) {
    float width = max(.001, max(halfWidth, .55 * fwidth(value)));
    return smoothstep(lo - width, lo + width, value);
}
float3 safeUnit(float3 x) {
    return x * rsqrt(max(dot(x,x), 1e-10));
}

// Filter four independent comparisons. Interpolating the depth first would
// create a false surface between the figure and the distant background.
float behind(Texture2D<float> z, float2 pixel, float2 invSize, float cutoff) {
    float2 p = clamp(pixel, frame.raster.xy + .5, frame.raster.xy + frame.screen.xy - .5);
    float4 depths = z.GatherRed(pointClamp, p * invSize);
    float2 f = frac(p - .5);
    float4 w = float4(1 - f.x, f.x, f.x, 1 - f.x) * float4(f.y, f.y, 1 - f.y, 1 - f.y);
    return dot(w, 1 - step(cutoff, depths));
}

float2 inkAndRim(float2 p, float z, float width, float2 key) {
    Texture2D<float> depth = ResourceDescriptorHeap[frame.contact.x];
    uint w, h;
    depth.GetDimensions(w, h);
    float2 invSize = 1.0 / float2(w,h);
    float span = width * frame.screen.y / 1080;
    float footprint = (frame.ground.w ? 1 : z) * 2 / (frame.screen.y * max(.001, length(frame.vp[1].xyz)));
    // A surface must separate by more than the local slope tolerance.
    // This avoids parallel lines on the bridge of a nose or along a floor.
    float d = z + .006 + footprint * (3.2 + 2.1 * span);
    float nearZ = frame.lens.x, farZ = frame.lens.y;
    float cutoff = (farZ - d) / (farZ - nearZ);
    if (!frame.ground.w) cutoff *= nearZ / d;
    float2 stepX = float2(span,0);
    float outline = max(max(behind(depth, p + stepX.xy, invSize, cutoff), behind(depth, p - stepX.xy, invSize, cutoff)),
                        max(behind(depth, p + stepX.yx, invSize, cutoff), behind(depth, p - stepX.yx, invSize, cutoff)));
    float rim = behind(depth, p + key * (2.1 * span + .58), invSize, cutoff);
    return float2(outline, rim * (1 - outline));
}

// A short, softened cast onto the upper face. Sample towards the projected
// key, clipping out objects farther from the face than the chosen ray bias.
float fringe(float2 p, float z, float2 key, float reach) {
    Texture2D<float> depth = ResourceDescriptorHeap[frame.contact.x];
    float nearZ = frame.lens.x, farZ = frame.lens.y;
    float2 dist = max(nearZ, z - float2(.009,reach));
    float2 limit = (farZ - dist) / (farZ - nearZ);
    if (!frame.ground.w) limit *= nearZ / dist;
    float scale = frame.screen.y * length(frame.vp[1].xyz) * .5 / (frame.ground.w ? 1 : max(.001,z));
    float2 delta = key * min(reach*.026,.007) * scale;
    float response = 0;
    [unroll]
    for (int j = 0; j < 4; ++j) {
        float2 q = clamp(p + delta * (.58 + .205*j), frame.raster.xy, frame.raster.xy + frame.screen.xy - 1);
        float d = depth[int2(q)];
        response += float(d > limit.x && d < limit.y);
    }
    return response * .25;
}

float faceRamp(float3 front, float3 sun, float2 map, bool painted, float threshold, float softness) {
    // The basis follows the deformed geometry, so a head turn is independent
    // of the character root. A zenith light tends smoothly to full illumination.
    float2 a = front.xz * rsqrt(max(dot(front.xz,front.xz),1e-7));
    float2 b = sun.xz * rsqrt(max(dot(sun.xz,sun.xz),1e-7));
    float cosine = clamp(dot(a,b), -1, 1);
    float angle = acos(cosine) / Pi;
    float side = smoothstep(-.055, .055, dot(float2(a.y,-a.x), b));
    float end = painted ? lerp(map.x,map.y,side) : .6;
    float lit = band(threshold, softness, end - angle);
    return lerp(lit, saturate(sun.y), smoothstep(.965,1,abs(sun.y)));
}

struct Paint {
    float3 direct;
    float3 ambient;
};

// Artist-authored transfer from shadow to light. Sample row centres, even
// in a two-row day/night palette. A screen derivative across a terminator
// must never pull in another row through an implicitly selected mip level.
float4 rampSample(uint id, float amount) {
    Texture2D<float4> palette = ResourceDescriptorHeap[NonUniformResourceIndex(id)];
    uint w,h;
    palette.GetDimensions(w,h);
    float2 span = float2(w,h);
    float2 position = float2(saturate(amount),frame.reflection.w);
    float4 value = palette.SampleLevel(linearClamp, (.5 + position*(span - 1)) / span, 0);
    return float4(linearColor(value.rgb), value.a);
}

Paint illustrate(Vertex i, DrawData item, MaterialPoint s, float3 n, float3 v,
                 float z, float3 local, float3 env, float visibility, float cloud, float ao) {
    FinishData m = finishes[item.finish - 1];
    uint mode = m.illustration.x;
    bool portrait = mode == Face || mode == Eye;
    bool skin = mode == Skin || mode == Face;
    bool strands = mode == Hair;
    bool leaves = mode == Foliage;
    float3 sun = frame.sunDir.xyz;
    float3 irradiance = sunIrradiance(i.world.y);
    float3 sky = frame.ambient.rgb;
    float3 base = s.base;
    float3 right = safeUnit(frame.vp[0].xyz), up = safeUnit(frame.vp[1].xyz);
    float2 screenKey = float2(dot(right,sun), -dot(up,sun));
    float nl = dot(n, sun), nv = saturate(dot(n,v));
    float3 h = safeUnit(sun + v);
    float nh = saturate(dot(n,h));
    float4 mask = float4(.5,.5,1,1);
    if (m.illustration.y)
        mask = surfaceMap(m.illustration.y, i.uv);

    float lit;
    if (portrait) {
        lit = faceRamp(i.axis, sun, mask.rg, m.illustration.y != 0, m.ramp.x, m.ramp.y);
        if (mode == Eye) lit = .76 + .24 * lit;
    } else {
        float terminator = nl + mask.r - .5;
        if (leaves) terminator = lerp(terminator, .44 * abs(nl) + .11, item.properties.z);
        lit = band(m.ramp.x, m.ramp.y, terminator);
    }
    // Keep the key readable without imprinting the HDR sky hue twice:
    // the painted shadow tint already encodes the artist's colour choice.
    float sunY = dot(irradiance, luma);
    float skyY = dot(sky, luma);
    float diffuseFill = .075 + .79 * sqrt(skyY);
    float sunFill = .237 * sqrt(sunY);
    float fill = diffuseFill + sunFill;
    // A small part of the incident key wraps around a backlit form.
    float back = smoothstep(.31,.965,-dot(v,sun)) * saturate(sunY*1.55);
    fill += back * (portrait ? .215 : skin ? .126 : strands ? .117 : .065);
    float3 keyTint = lerp(1, irradiance / max(.15,sunY), .29);
    float3 airTint = lerp(1, sky / max(.10,skyY), skin ? .09 : .2);
    float light = visibility < 0 ? 1 : visibility;
    float shadow = light * (.46 + .54 * cloud);
    float lightBand = lit * lerp(portrait ? .32 : .08, 1, shadow) * saturate(sunY * 2);
    float3 cool = lerp(1, m.shade.rgb, m.shade.a) * airTint;
    float slope = portrait ? 1 : .90 + .14 * saturate(nl);
    float shade = portrait ? 1 : lerp(.86,1.04,saturate(.55 + .5 * n.y));
    float3 tint = lerp(cool * shade, keyTint * slope, lightBand);
    if (m.illustration.w) {
        float4 tone = rampSample(m.illustration.w, lightBand);
        float3 incident = lerp(airTint * shade, keyTint * slope, lightBand);
        tint = lerp(tint, incident * tone.rgb, tone.a);
    }
    float ambientWeight = lerp(1, ao, portrait ? .055 : skin ? .27 : .52);
    float3 color = base * tint * fill * ambientWeight;
    if (mode == Face && m.illustration.y && m.accents.z > .009 && m.accents.x > 0 &&
        !(item.flags.y & Transparent) && frame.contact.x) {
        float shadowLine = fringe(i.clip.xy, z, screenKey, m.accents.z) * mask.a;
        if (m.illustration.w) {
            float4 dark = rampSample(m.illustration.w, 0);
            cool = lerp(cool, airTint * dark.rgb, dark.a);
        }
        color *= lerp(1, cool, .72 * shadowLine);
    }
    if (skin) {
        float warm = 4 * lit * (1 - lit);
        color += base * float3(.105,.012,.003) * warm * shadow * fill;
    }
    if (leaves) {
        float glow = pow(saturate(-dot(v,sun)), 3);
        color += base * float3(.52,.40,.18) * item.properties.z * glow * shadow * fill;
    }

    // Two broad stylised lobes stay legible at distance. The narrow lobe
    // tracks the roughness map and its edge is integrated over the pixel.
    float tight = .995 - .11 * s.rough;
    float gloss = .65 * band(tight,.011 + .039 * s.rough,nh) + .35 * band(tight - .14,.055,nh);
    if (strands) {
        float3 pole = safeUnit(i.axis);
        float3 fiber = safeUnit(pole - n * dot(n, pole));
        float3 halfSky = safeUnit(v + .36 * sun + float3(0,.48,0));
        float flow = dot(fiber,halfSky) + (mask.g - .5)*.34;
        // Two ribbons on a tangent field, with filtered ends rather than
        // a round solid highlight over the crown. Fade the singular pole.
        float ribbon = 1 - band(.049,.023,abs(flow));
        float slash = 1 - band(.015,.012,abs(flow - .103));
        float cap = dot(n,halfSky);
        float arc = smoothstep(.20,.83,cap) * (1 - smoothstep(.85,.985,abs(dot(n,pole))));
        float glare = band(.67,.35,cap) * (1 - band(.49,.22,abs(flow)));
        gloss = (.67 * ribbon + .45 * slash + .109 * glare) * arc * (.42 + .58*nv);
    }
    if (mode == Eye) {
        gloss = band(.9975,.0018,nh);
        if (m.illustration.y) {
            // Painted iris gradient and a masked mobile reflection.
            color *= lerp(.41,1.17,mask.r);
            float2 centre = .5 + float2(dot(v,right), dot(v,up)) * .12;
            float2 delta = (i.uv - centre) * float2(1,1.12);
            float caustic = (1 - band(.39,.049,length(delta))) * mask.g;
            color += caustic * (base*.34 + float3(.012,.019,.035)) * fill;
        }
    }
    if (mode == Face) gloss = .36 + .64 * smoothstep(.09,.48,nl);
    float metallic = s.metal;
    float3 sheen = lerp(float3(.88,.93,1), .42 + base * .84, metallic);
    float3 glint = sheen * gloss * (.26 + .74 * shadow) * (.5 + .5 * lit);
    if (strands)
        glint = gloss * (.37 + .63 * shadow) * (.42 + .58 * lit) * lerp(float3(.38,.54,.95),sheen,shadow);
    if (m.illustration.z) {
        // View-space capture, stabilised towards the edge of wide lenses.
        float3 normal = n + (1 - nv) * (v + safeUnit(frame.vp[3].xyz));
        float2 uv = float2(dot(normal,right), -dot(normal,up)) * .49 + .5;
        Texture2D<float4> cap = ResourceDescriptorHeap[NonUniformResourceIndex(m.illustration.z)];
        float3 matcap = linearColor(cap.Sample(linearClamp,saturate(uv)).rgb);
        glint += matcap * m.accents.y * (.45 + .55 * shadow) * (.49 + .51 * base);
    }

    float2 strokeMask = 0;
    if (m.accents.x > 0 && !(item.flags.y & Transparent) && frame.contact.x)
        strokeMask = inkAndRim(i.clip.xy, z, m.accents.x, screenKey);
    float fresnel = 1 - band(.28,.135,nv);
    float edge = fresnel * saturate(.4 + nl) * (.48 + .52 * lit);
    edge = max(edge, strokeMask.y * .91);
    float tangent = saturate(.51 + 2.12 * nl + .49 * n.y);
    float contour = max(strokeMask.y, fresnel * tangent);
    edge += contour * back * (1.65 + .94 * tangent) * (.42 + .58 * shadow);
    float3 rim = lerp(float3(.65,.83,1), float3(1,.89,.7), saturate(nl + .4));
    rim = lerp(rim, clamp(irradiance / max(.12, sunY), .23, 2.1), .83 * back);
    float3 accents = rim * edge * m.ramp.w * (mode == Face ? 1 : mask.a) + glint * m.ramp.z * mask.b;
    float pen = strokeMask.x * m.ink.a * (1 - .42 * back * tangent);
    float3 ink = m.ink.rgb * (.75 + .25 * lightBand);
    Paint result;
    float3 pigment = lerp(color, ink * fill, pen);
    float3 ambient = min(pigment, lerp(base * cool * shade * ambientWeight, ink, pen) * diffuseFill);
    result.ambient = ambient + min(env,1) * metallic * .12 * (1 - pen);
    // Compress a nearby lamp as a single RGB triplet. A specular peak
    // cannot bleach the face or replace its painted terminator.
    float strength = max(local.x,max(local.y,local.z));
    float limit = portrait ? .17 : skin ? .39 : strands ? .57 : lerp(.84,2.8,metallic);
    float3 lamps = local * ((portrait ? .29 : .68) / (1 + strength / limit));
    result.direct = pigment - ambient + (accents * fill + lamps) * (1 - pen);
    return result;
}
#endif
