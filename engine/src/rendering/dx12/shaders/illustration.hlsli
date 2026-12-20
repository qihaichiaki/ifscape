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
        lit = faceRamp(i.forward, sun, mask.rg, m.illustration.y != 0, m.ramp.x, m.ramp.y);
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
    float fill = .13 + .82 * sqrt(skyY) + .23 * sqrt(sunY);
    float3 keyTint = lerp(1, irradiance / max(.15,sunY), .29);
    float3 airTint = lerp(1, sky / max(.10,skyY), skin ? .09 : .2);
    float light = visibility < 0 ? 1 : visibility;
    float shadow = light * (.46 + .54 * cloud);
    float lightBand = lit * lerp(portrait ? .32 : .08, 1, shadow);
    float3 cool = lerp(1, m.shade.rgb, m.shade.a) * airTint;
    float slope = portrait ? 1 : .90 + .14 * saturate(nl);
    float shade = portrait ? 1 : lerp(.86,1.04,saturate(.55 + .5 * n.y));
    float3 tint = lerp(cool * shade, keyTint * slope, lightBand);
    float3 color = base * tint * fill;
    color *= lerp(1, ao, portrait ? .055 : skin ? .27 : .52);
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
    float gloss = .74 * band(tight,.011,nh) + .26 * band(tight - .14,.055,nh);
    if (strands) {
        float3 eyeHalf = safeUnit(v + float3(.28 * sun.x, .74 + .18 * sun.y, .28 * sun.z));
        float crown = dot(n, eyeHalf);
        float stroke = band(.935,.022,crown) * (1 - band(.99,.012,crown));
        float highlight = band(.982,.015,crown);
        gloss = (.58 * stroke + .58 * highlight) * smoothstep(-.04,.34,n.y) * (.38 + .62 * nv);
    }
    if (mode == Eye) gloss = band(.9975,.0018,nh);
    float metallic = s.metal;
    float3 sheen = lerp(float3(.88,.93,1), .42 + base * .84, metallic);
    float3 glint = sheen * gloss * (.26 + .74 * shadow) * (.5 + .5 * lit);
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
    float3 rim = lerp(float3(.65,.83,1), float3(1,.89,.7), saturate(nl + .4));
    float3 accents = rim * edge * m.ramp.w * mask.a + glint * m.ramp.z * mask.b;
    float pen = strokeMask.x * m.ink.a;
    float3 ink = m.ink.rgb * (.75 + .25 * lightBand);
    Paint result;
    result.ambient = lerp(color, ink * fill, pen);
    result.direct = (accents * fill + local * .66 + min(env,1) * metallic * .12) * (1 - pen);
    return result;
}
#endif
