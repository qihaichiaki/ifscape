// The rasterizer and ray hits evaluate the same surface stack. Texture
// gradients come from a fragment quad or a ray footprint on the UV chart.
struct Finish {
    float3 coatN;
    float weight, rough, dielectric;
    float3 tangent;
    float brush, transmission;
    float4 sheen;
};
Finish finishAt(uint key, float2 uv, float2 dx, float2 dy, float3 smoothN, float4 tangent,
                float3 n, bool front) {
    Finish f = (Finish)0;
    f.dielectric = .04;
#ifndef IFSCAPE_BASIC
    [branch]
    if (!key) return f;
    FinishData m = finishes[key - 1];
    f.dielectric = m.coat.w;
    [branch]
    if (any(m.sheen.rgb>0)) {
        f.sheen = m.sheen;
        if (m.sheenMaps.x)
            f.sheen.rgb *= linearColor(filteredMap(m.sheenMaps.x,uv,dx,dy).rgb);
        if (m.sheenMaps.y)
            f.sheen.w *= filteredMap(m.sheenMaps.y,uv,dx,dy).a;
        f.sheen.w = clamp(f.sheen.w,.075,1);
    }
#ifndef IFSCAPE_SOLID
    f.transmission = m.refraction;
    if (m.refractionMap)
        f.transmission *= filteredMap(m.refractionMap,uv,dx,dy).r;
#endif
    [branch]
    if (m.coat.x > 0) {
        f.weight = m.coat.x;
        float r = m.coat.y;
        if (m.maps.x) f.weight *= filteredMap(m.maps.x,uv,dx,dy).r;
        if (m.maps.y) r *= filteredMap(m.maps.y,uv,dx,dy).g;
        f.rough = clamp(r,.075,1);
        // Clear lacquer follows the unperturbed surface unless the asset
        // explicitly supplies a second normal texture.
        float3 normal = normalize(smoothN);
        if (m.maps.z)
            normal = applyNormal(normal,tangent.xyz,tangent.w,filteredMap(m.maps.z,uv,dx,dy).rgb,m.coat.z);
        f.coatN = front ? normal : -normal;
    }
    [branch]
    if (m.brush.x > 0) {
        float2 d = float2(1,0);
        float strength = m.brush.x;
        if (m.maps.w) {
            float3 tex = filteredMap(m.maps.w,uv,dx,dy).rgb;
            d = tex.rg * 2 - 1;
            strength *= tex.b;
        }
        d = d * m.brush.y + float2(-d.y,d.x)*m.brush.z;
        float3 normal = normalize(smoothN);
        float3 t = tangent.xyz - dot(tangent.xyz,normal)*normal;
        float3 axis = t*d.x + cross(normal,t)*tangent.w*d.y;
        axis -= n * dot(n,axis);
        float len = dot(axis,axis);
        if (len > 1e-18) {
            f.tangent = axis * rsqrt(len);
            f.brush = strength;
        }
    }
#endif
    return f;
}

float topWeight(Finish f, float3 v) {
    return f.weight * (.04 + .96*fresnelWeight(abs(dot(f.coatN,v))));
}

float3 brushedLight(Finish f, float3 n, float3 v, float3 l, float3 diffuse, float3 f0, float rough) {
    float nl = saturate(dot(n,l));
    if (nl <= 0) return 0;
    float nv = max(dot(n,v),.0001);
    float3 h = (l+v) * rsqrt(max(dot(l+v,l+v),1e-12));
    float3 t = f.tangent, b = cross(n,t);
    float rb = rough*rough;
    float rt = lerp(rb,1,f.brush*f.brush);
    float3 scaled = float3(dot(t,h)/rt, dot(b,h)/rb, saturate(dot(n,h)));
    float h2 = dot(scaled,scaled);
    float distribution = rcp(max(1e-9,Pi * rt*rb * h2*h2));
    float lv = nl * length(float3(rt*dot(t,v),rb*dot(b,v),nv));
    float ll = nv * length(float3(rt*dot(t,l),rb*dot(b,l),nl));
    float smith = .5 / max(.0001,lv+ll);
    float3 spec = lerp(f0,1,fresnelWeight(dot(v,h)));
    return ((1-spec)*diffuse/Pi + spec*(distribution*smith))*nl;
}

float3 layeredLight(Finish f, float top, float3 n, float3 v, float3 l,
                    float3 diffuse, float3 f0, float rough) {
    float3 base;
    [branch]
    if (f.brush > 0) base = brushedLight(f,n,v,l,diffuse,f0,rough);
    else base = lighting(n,v,l,diffuse,f0,rough);
    [branch]
    if (any(f.sheen.rgb>0)) base = sheenDirect(f.sheen,n,v,l,base);
    [branch]
    if (top > 0) {
        float3 shell = lighting(f.coatN,v,l,0,1,f.rough);
        base = lerp(base,shell,top);
    }
    return base;
}

// Use a bent direction for the prefiltered environment. Keep diffuse
// irradiance and the Fresnel angle on the actual shading normal.
float3 brushedNormal(Finish f, float3 n, float3 v, float rough) {
    if (f.brush <= 0) return n;
    float3 axis = cross(n,f.tangent);
    float3 projected = v - axis*dot(axis,v);
    float w = 1 - f.brush*(1 - rough);
    float3 bent = lerp(projected,n,w*w*w*w);
    return dot(bent,bent)>1e-10 ? normalize(bent) : n;
}

// Evaluate both lobes for image-based lighting. The real-time reflection
// buffer carries one incident ray per pixel. Trace the sharper, stronger
// lobe and retain the environment result for the other one.
bool topRay(Finish f, float top, float3 f0, float rough) {
    float energy = max(max(f0.r,f0.g),f0.b);
    return top * max(.01,rough*rough) > (1-top)*energy*max(.01,f.rough*f.rough);
}
float3 layeredEnvironment(Finish f, float top, float3 p, float3 n, float3 face, float3 v,
                         float3 diffuse, float3 f0, float rough, out float3 specular, out float3 gain,
                         out float tracedRough) {
    float3 dir = reflect(-v,brushedNormal(f,n,v,rough));
    float3 base = environmentLight(p,n,face,v,dir,diffuse,f0,rough,specular,gain,f.sheen);
    tracedRough = rough;
    [branch]
    if (top > 0) {
        float3 coatSpec,coatGain;
        float3 shell = environmentLight(p,f.coatN,face,v,reflect(-v,f.coatN),0,1,f.rough,coatSpec,coatGain,0);
        base = lerp(base,shell,top);
        if (topRay(f,top,f0,rough)) {
            specular = coatSpec*top;
            gain = coatGain*top;
            tracedRough = f.rough;
        } else {
            specular *= 1-top;
            gain *= 1-top;
        }
    }
    return base;
}
