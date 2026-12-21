in vec2 uv;
in vec4 vertex;
in vec3 world;
in vec3 normalWS;
in vec4 tangentWS;
flat in vec3 objectColor;
uniform sampler2D albedoMap;
uniform sampler2D metalRoughMap;
uniform sampler2D emissiveMap;
uniform sampler2D normalMap;
uniform sampler2D occlusionMap;
uniform vec4 factor;
uniform vec2 material;
uniform vec2 maps;
uniform vec3 emissive;
uniform float glow;
uniform float transmission;
uniform float alphaCutoff;
uniform float nearFade;
uniform vec4 clipPlane;
uniform sampler2D mirrorMap;
uniform vec4 mirrorView;
uniform vec2 invSize;
uniform float mirrorAmount;
uniform mat4 viewProjection;
uniform bool receiveShadow;
uniform bool unlit;
uniform bool blendMode;
uniform bool coverage;
#ifdef IFSCAPE_GPU_GRID
uniform sampler2D horizonMap;
uniform float horizonStrength;
#endif
#ifdef IFSCAPE_REFLECTIONS
#include "reflection_normal.glsl"
layout(location=2) out vec2 surfaceOct;
layout(location=3) out vec4 screenWeight;
layout(location=4) out vec3 probeLobe;
#endif
#ifdef IFSCAPE_MOTION
in vec4 priorClip;
uniform vec2 jitter,orthographic;
uniform bool writeMotion;
layout(location=0) out vec4 frag;
layout(location=1) out vec4 velocity;
void motionVector() {
    bool ortho=orthographic.y>0.0;
    float depth=ortho?mix(orthographic.x,orthographic.y,gl_FragCoord.z):1.0/gl_FragCoord.w;
    velocity=vec4(0,0,-1,depth);
    if (priorClip.w<=0.0 || abs(priorClip.z)>priorClip.w) return;
    vec3 previous=priorClip.xyz/priorClip.w*.5+.5;
    // Store motion in pixels, with jitter removed from both endpoints.
    vec2 delta=previous.xy/invSize-gl_FragCoord.xy+jitter;
    float oldDepth=ortho?mix(orthographic.x,orthographic.y,previous.z):priorClip.w;
    velocity=vec4(delta,oldDepth,depth);
}
#elif defined(IFSCAPE_REFLECTIONS)
layout(location=0) out vec4 frag;
#else
out vec4 frag;
#endif
#include "lighting.glsl"
#include "atmosphere.glsl"
#include "lod.glsl"
#ifdef IFSCAPE_GPU_GRID
uniform int fadeSamples;
// Split coverage within a pixel before dithering its fractional remainder.
// Rotating the first tap decorrelates coverage from foliage alpha-to-coverage.
int fadeMask(float weight,uvec2 pixel) {
    if (weight>=1.0) return -1;
    float fraction=weight*float(fadeSamples);
    int taken=int(fraction)+int(fract(fraction)>coverageThreshold(pixel));
    int bits=(1<<taken)-1;
    int shift=int((pixel.x+3u*pixel.y)%uint(fadeSamples));
    return (bits<<shift)|(bits>>(fadeSamples-shift));
}
#endif
#include "probes.glsl"
#include "irradiance.glsl"
#ifdef IFSCAPE_DIFFUSE_CAPTURE
uniform float fieldRange;
#endif

vec3 linearColor(vec3 c) {
    return mix(c/12.92,pow((c+.055)/1.055,vec3(2.4)),greaterThan(c,vec3(.04045)));
}
#include "terrain.glsl"
vec3 mappedNormal(vec3 n,vec3 bump) {
    if (maps.x==0.0) return n;
    vec3 t=tangentWS.xyz;
    float handed=tangentWS.w;
    if (abs(handed)<.5) {
        // glTF allows tangent-less meshes. Recover the UV frame locally,
        // preserving the sign of mirrored charts and degenerate UV fallback.
        vec2 a=dFdx(uv),b=dFdy(uv);
        float det=a.x*b.y-b.x*a.y;
        t=(dFdx(world)*b.y-dFdy(world)*a.y)*sign(det);
        handed=sign(det)*(gl_FrontFacing?1.0:-1.0);
    }
    t-=n*dot(t,n);
    if (dot(t,t)<1.e-18) return n;
    t=normalize(t);
    vec3 value=bump*2.0-1.0;
    value.xy*=maps.x;
    if (dot(value,value)<1.e-12) return n;
    return normalize(mat3(t,cross(n,t)*handed,n)*value);
}
vec4 liveReflection(vec3 r,float rough) {
    if (mirrorView.w==0.0 || mirrorAmount<=0.0) return vec4(0);
    vec2 center=gl_FragCoord.xy*invSize;
    vec4 along=viewProjection*vec4(reflect(r,mirrorView.xyz),0.0);
    // Normal-map perturbations are bounded in screen space. Flat mirrors
    // sample their exact projected pixel, including in orthographic views.
    vec2 at=center;
    if (along.w>.0001) at+=clamp(along.xy/along.w*.5+.5-center,vec2(-.045),vec2(.045));
    float edge=min(min(at.x,at.y),1.0-max(at.x,at.y));
    float weight=mirrorAmount*smoothstep(-.03,.002,edge);
    float width=max(1.0,rough*rough*.11*float(textureSize(mirrorMap,0).y));
    vec3 radiance=textureLod(mirrorMap,at,log2(width)).rgb;
    return vec4(radiance,weight);
}
vec3 shade(vec3 base,vec3 n,vec3 v,vec3 orm) {
    vec2 mr=orm.bg;
    float metal=clamp(material.x*mr.x,0.0,1.0);
    float rough=clamp(material.y*mr.y,.075,1.0);
    // Widen subpixel specular highlights from steeply varying normals.
    vec3 dx=dFdx(n),dy=dFdy(n);
    rough=sqrt(min(1.0,rough*rough+min(.12,.18*(dot(dx,dx)+dot(dy,dy)))));
    vec3 f0=mix(vec3(.04),base,metal);
    vec3 diffuse=base*(1.0-metal);
    float visible=receiveShadow?visibility(world,n):1.0;
    vec3 lit=lighting(n,v,toSun,diffuse,f0,rough);
    if (transmission>0.0) {
        // Thin cloth and foliage. Backlighting is diffuse, modulated by the
        // same sun occlusion as the front, with a soft forward scatter lobe.
        float side=clamp(.32-.68*dot(n,toSun),0.0,1.0);
        float forward=pow(max(0.0,dot(v,-toSun)),4.0);
        lit+=diffuse*transmission*side*(.23+.52*forward);
    }
    vec3 direct=lit*sunlight*visible*cloudShadow(world,toSun);
    direct+=nearby(world,n,v,diffuse,f0,rough,receiveShadow);
    vec4 field=fieldDiffuse(world,n,normalize(normalWS)*(gl_FrontFacing?1.0:-1.0));
#ifdef IFSCAPE_DIFFUSE_CAPTURE
    // The previous completed grid supplies additional diffuse bounces.
    // Neither the artist's ambient approximation nor glossy highlights
    // should become baked emissive energy.
    return direct+field.rgb*field.a*clamp(diffuse,vec3(0),vec3(1))*.96;
#else
    float hemi=.5+.5*n.y;
    vec3 ambient=mix(mix(ground*.32,atmosphere*.8,hemi),field.rgb,field.a);
    vec3 r=reflect(-v,n);
    vec3 env=mix(ground*.48,atmosphere,smoothstep(-.55,.65,r.y));
    env=mix(env,fogColor,.48*exp(-abs(r.y)*4.5));
    // At grazing angles a broad distribution still samples the whole
    // hemisphere. A perfect mirror's unit grazing term washes out rough cloth.
    float grazing=1.0-clamp(dot(n,v),0.0,1.0);
    vec3 f=mix(f0,max(vec3(1.0-rough),f0),grazing*grazing*grazing*grazing*grazing);
    vec4 planar=liveReflection(r,rough);
    vec3 reflectance=f*(1.0-.67*rough);
    vec3 lobe=env*reflectance*(1.0-planar.a);
    vec3 gain=reflectance*(1.0-planar.a);
    vec3 indirect=ambient*diffuse*(1.0-f*.75)+lobe;
    indirect=indirectLight(indirect,n,v,r,diffuse,f0,rough,1.0-planar.a,field,lobe,gain);
#ifdef IFSCAPE_GPU_GRID
    if (horizonStrength>0.0 && !blendMode) {
        float obscured=texelFetch(horizonMap,ivec2(gl_FragCoord.xy),0).r*horizonStrength;
        // Keep direct and emissive energy, specular mirrors and fog separate.
        // Bright diffuse surfaces scatter some energy back into creases.
        vec3 visibility=1.0-obscured*mix(.38,1.0,max(rough,1.0-metal))*(1.0-.28*diffuse);
        indirect*=visibility;
        lobe*=visibility;
        gain*=visibility;
    }
#endif
    indirect+=planar.rgb*reflectance*planar.a;
    float ao=mix(1.0,orm.r,maps.y);
    if (receiveShadow) ao*=indirectVisibility(world,n);
#ifdef IFSCAPE_REFLECTIONS
    screenWeight=vec4(gain*ao,rough);
    probeLobe=lobe*ao;
#endif
    return direct+indirect*ao;
#endif
}
void main() {
    if (dot(clipPlane,vec4(world,1))<0.0) discard;
#ifdef IFSCAPE_GPU_GRID
    gl_SampleMask[0]=-1;
    if (fadeSamples>1) {
        uvec2 pixel=uvec2(gl_FragCoord.xy);
        int mask=fadeMask(abs(lodWeight),pixel);
        if (lodWeight<0.0) mask=~mask;
        if (nearFade!=0.0 || cutaway.w>0.0)
            mask&=fadeMask(nearCoverage(eye,world,nearFade),pixel.yx+uvec2(1u,0u));
        if ((mask&((1<<fadeSamples)-1))==0) discard;
        gl_SampleMask[0]=mask;
    } else
#endif
    if (!lodVisible() || !nearVisible(eye,world,nearFade)) discard;
    vec3 base,bump,orm;
    float alpha=factor.a*vertex.a;
    if (groundScale.x>0.0) {
        terrainSurface(base,bump,orm);
    } else {
        vec4 texel=texture(albedoMap,uv);
        alpha=texel.a*factor.a*vertex.a;
        base=linearColor(texel.rgb);
        bump=maps.x==0.0?vec3(0):texture(normalMap,uv).rgb;
        orm=unlit?vec3(1):vec3(texture(occlusionMap,uv).r,texture(metalRoughMap,uv).gb);
    }
    if (coverage) {
        alpha=clamp((alpha-alphaCutoff)/max(.18,fwidth(alpha))+.5,0.0,1.0);
        if (alpha==0.0) discard;
    } else if (alpha<alphaCutoff) discard;
    base*=factor.rgb*vertex.rgb;
    vec3 n=mappedNormal(normalize(normalWS),bump);
    if (!gl_FrontFacing) n=-n;
    vec3 v=normalize(eye-world);
    if (transmission>0.0 && dot(n,v)<0.0) n=-n;
#ifdef IFSCAPE_REFLECTIONS
    surfaceOct=encodeOct(n);
    screenWeight=vec4(0);
    probeLobe=vec3(0);
#endif
    vec3 color=unlit?base:shade(base,n,v,orm);
    color+=(emissive+objectColor*glow)*linearColor(texture(emissiveMap,uv).rgb);
#ifdef IFSCAPE_DIFFUSE_CAPTURE
    frag=vec4(clamp(color,vec3(0),vec3(128)),min(1.0,distance(eye,world)/fieldRange));
#else
    frag=vec4(aerial(world,v,min(color,vec3(128))),blendMode||coverage?alpha:1.0);
#ifdef IFSCAPE_REFLECTIONS
    // Replace only the attenuated specular component. Leave direct light,
    // fog, emissive color, indirect diffuse and planar mirrors untouched.
    screenWeight.rgb*=reflectionTransmission;
    probeLobe=min(probeLobe*reflectionTransmission,frag.rgb);
#endif
#endif
#ifdef IFSCAPE_MOTION
    if (writeMotion) {
        motionVector();
        // View depth is positive. Borrow its sign for the resolve only where
        // a fractional coverage tap still had to be spatially distributed.
        float leftover=fract(abs(lodWeight)*float(fadeSamples));
        if (fadeSamples>1 && (min(leftover,1.0-leftover)>.001 ||
                              nearFade<0.0 || (nearFade>0.0 && distance(eye,world)<nearFade) ||
                              (cutaway.w>0.0 && nearCoverage(eye,world,nearFade)<1.0)))
            velocity.w=-velocity.w;
    }
#endif
}
