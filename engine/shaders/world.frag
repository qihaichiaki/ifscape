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
uniform float clipBelow;
uniform bool receiveShadow;
uniform bool unlit;
uniform bool blendMode;
uniform bool coverage;
out vec4 frag;
#include "lighting.glsl"
#include "atmosphere.glsl"
#include "lod.glsl"
#include "probes.glsl"

vec3 linearColor(vec3 c) {
    return mix(c/12.92,pow((c+.055)/1.055,vec3(2.4)),greaterThan(c,vec3(.04045)));
}
vec3 mappedNormal(vec3 n) {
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
    vec3 value=texture(normalMap,uv).xyz*2.0-1.0;
    value.xy*=maps.x;
    return normalize(mat3(t,cross(n,t)*handed,n)*value);
}
vec3 shade(vec3 base,vec3 n,vec3 v) {
    vec2 mr=texture(metalRoughMap,uv).bg;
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
    float hemi=.5+.5*n.y;
    vec3 ambient=mix(ground*.32,atmosphere*.8,hemi);
    vec3 r=reflect(-v,n);
    vec3 env=mix(ground*.48,atmosphere,smoothstep(-.55,.65,r.y));
    env=mix(env,fogColor,.48*exp(-abs(r.y)*4.5));
    // At grazing angles a broad distribution still samples the whole
    // hemisphere. A perfect mirror's unit grazing term washes out rough cloth.
    float grazing=1.0-clamp(dot(n,v),0.0,1.0);
    vec3 f=mix(f0,max(vec3(1.0-rough),f0),grazing*grazing*grazing*grazing*grazing);
    vec3 indirect=ambient*diffuse*(1.0-f*.75)+env*f*(1.0-.67*rough);
    indirect=indirectLight(indirect,n,v,r,diffuse,f0,rough);
    float ao=mix(1.0,texture(occlusionMap,uv).r,maps.y);
    if (receiveShadow) ao*=indirectVisibility(world,n);
    return direct+indirect*ao;
}
void main() {
    if (world.y<clipBelow || !lodVisible()) discard;
    vec4 texel=texture(albedoMap,uv);
    float alpha=texel.a*factor.a*vertex.a;
    if (coverage) {
        alpha=clamp((alpha-alphaCutoff)/max(.18,fwidth(alpha))+.5,0.0,1.0);
        if (alpha==0.0) discard;
    } else if (alpha<alphaCutoff) discard;
    vec3 base=linearColor(texel.rgb)*factor.rgb*vertex.rgb;
    vec3 n=mappedNormal(normalize(normalWS));
    if (!gl_FrontFacing) n=-n;
    vec3 v=normalize(eye-world);
    if (transmission>0.0 && dot(n,v)<0.0) n=-n;
    vec3 color=unlit?base:shade(base,n,v);
    color+=(emissive+objectColor*glow)*linearColor(texture(emissiveMap,uv).rgb);
    frag=vec4(aerial(world,v,min(color,vec3(128))),blendMode||coverage?alpha:1.0);
}
