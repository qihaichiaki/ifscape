#include "panorama.glsl"
uniform sampler2D dfgMap;
uniform vec3 distantSH[9];
uniform float skyLevels;
uniform int roomCount;
uniform bool equalPriority;
uniform samplerCube roomA;
uniform samplerCube roomB;
uniform vec3 shA[9];
uniform vec3 shB[9];
uniform mat4 spaceA;
uniform mat4 spaceB;
uniform vec4 boxA;
uniform vec4 boxB;
uniform vec3 lightA;
uniform vec3 lightB;

// The baker folds in the cosine lobe and 1/pi. Negative ringing beyond a
// bright window is not physical and would subtract direct lighting.
vec3 irradiance(vec3 sh[9],vec3 n) {
    vec3 l=sh[0]+sh[1]*n.y+sh[2]*n.z+sh[3]*n.x;
    l+=sh[4]*(n.x*n.y)+sh[5]*(n.y*n.z)+sh[6]*(3.0*n.z*n.z-1.0);
    l+=sh[7]*(n.z*n.x)+sh[8]*(n.x*n.x-n.y*n.y);
    return max(l,vec3(0));
}
float influence(vec3 p,vec4 box) {
    vec3 delta=box.xyz-abs(p);
    float gap=min(min(delta.x,delta.y),delta.z);
    return box.w<=0.0?step(0.0,gap):smoothstep(0.0,box.w,gap);
}
vec3 projectRay(vec3 origin,vec3 dir,vec3 extent) {
    // Exit point of the ray inside the oriented room. The captured cube
    // lives at its centre. Parallel components must not produce 0/0.
    vec3 gap=extent-origin*sign(dir);
    vec3 t=gap/max(abs(dir),vec3(.000001));
    vec3 hit=origin+dir*min(min(t.x,t.y),t.z);
    return dot(hit,hit)<1.e-12?dir:hit;
}
vec3 indirectLight(vec3 fallback,vec3 n,vec3 v,vec3 r,vec3 diffuse,vec3 f0,float rough,float specularWeight,
                   vec4 field,inout vec3 lobe,inout vec3 gain) {
    if (distant.z<0.0 && roomCount==0) return fallback;
    vec2 dfg=textureLod(dfgMap,vec2(clamp(dot(n,v),0.0,1.0),rough),0.0).rg;
    vec3 spec=f0*dfg.x+dfg.y;
    // Return energy from repeated microfacet bounces under an isotropic
    // source. With a white conductor the two lobes sum to one.
    float lost=max(0.0,1.0-dfg.x-dfg.y);
    vec3 average=f0+(1.0-f0)/21.0;
    vec3 multiple=lost*spec*average/max(vec3(.001),1.0-lost*average);
    vec3 matte=diffuse*max(vec3(0),1.0-spec-multiple)+multiple;
    spec*=specularWeight;
    vec3 total=vec3(0);
    vec3 glossy=vec3(0);
    float weight=0.0;
    if (roomCount>0) {
        vec3 p=(spaceA*vec4(world,1)).xyz;
        weight=influence(p,boxA);
        if (weight>0.0) {
            vec3 dir=mat3(spaceA)*r;
            if (lightA.z>0.0) dir=projectRay(p,dir,boxA.xyz);
            vec3 light=mix(irradiance(shA,mat3(spaceA)*n)*lightA.x,field.rgb,field.a)*matte;
            vec3 reflection=textureLod(roomA,dir,rough*lightA.y).rgb*spec*lightA.x;
            light+=reflection;
            glossy+=reflection*weight;
            total+=light*weight;
        }
        if (roomCount>1) {
            vec3 q=(spaceB*vec4(world,1)).xyz;
            float w=influence(q,boxB);
            if (!equalPriority) w*=1.0-weight;
            if (w>0.0) {
                vec3 dir=mat3(spaceB)*r;
                if (lightB.z>0.0) dir=projectRay(q,dir,boxB.xyz);
                vec3 light=mix(irradiance(shB,mat3(spaceB)*n)*lightB.x,field.rgb,field.a)*matte;
                vec3 reflection=textureLod(roomB,dir,rough*lightB.y).rgb*spec*lightB.x;
                light+=reflection;
                glossy+=reflection*w;
                total+=light*w;
                weight+=w;
            }
        }
    }
    if (weight>=1.0) {
        lobe=glossy/weight;
        gain=spec;
        return total/weight;
    }
    if (distant.z>=0.0) {
        vec3 light=mix(irradiance(distantSH,skyDirection(n))*distant.z,field.rgb,field.a)*matte;
        lobe=textureLod(panorama,skyDirection(r),rough*skyLevels).rgb*spec*distant.z;
        gain=spec;
        light+=lobe;
        fallback=light;
    }
    lobe=glossy+lobe*(1.0-weight);
    gain=mix(gain,spec,weight);
    return total+fallback*(1.0-weight);
}
