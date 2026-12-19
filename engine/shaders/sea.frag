in vec3 world;
in vec2 slope;
uniform sampler2D underwater;
uniform sampler2D opaqueDepth;
uniform sampler2D planar;
uniform mat4 inverseView;
uniform mat4 viewProjection;
uniform vec3 deep;
uniform vec3 shallows;
uniform vec3 foam;
uniform vec4 tide;
uniform float clarity;
uniform float foamWidth;
uniform float reflection;
out vec4 frag;
#include "lighting.glsl"
#include "atmosphere.glsl"

float hash(vec2 p) {
    vec3 q=fract(vec3(p.xyx)*vec3(.1031,.1030,.0973));
    q+=dot(q,q.yzx+33.33);
    return fract((q.x+q.y)*q.z);
}
// Value and analytic gradient. Fade high frequencies before they alias.
vec3 noiseD(vec2 p) {
    vec2 j=floor(p), f=fract(p);
    vec2 t=f*f*(3.0-2.0*f);
    float a=hash(j), b=hash(j+vec2(1,0))-a, c=hash(j+vec2(0,1))-a;
    float d=hash(j+1.0)-a-b-c;
    return vec3(a+b*t.x+c*t.y+d*t.x*t.y,6.0*f*(1.0-f)*(vec2(b,c)+d*t.yx));
}
vec3 bottom(vec2 uv) {
    float depth=texture(opaqueDepth,uv).r;
    vec4 q=inverseView*vec4(uv*2.0-1.0,depth*2.0-1.0,1.0);
    return q.xyz/q.w;
}
void main() {
    vec2 uv=gl_FragCoord.xy/vec2(textureSize(opaqueDepth,0));
    vec3 v=normalize(eye-world);
    float time=tide.w;
    float distanceM=length(eye-world);
    vec2 p=world.xz/tide.z;
    vec2 footprint=fwidth(p);
    float lod=max(footprint.x,footprint.y);
    vec3 a=noiseD(p*vec2(.68,1.35)+time*vec2(.28,.51));
    mat2 rotation=mat2(.8,-.6,.6,.8);
    vec3 b=noiseD(rotation*p*vec2(1.6,3.2)-time*vec2(.47,1.15));
    vec3 d=noiseD(p*vec2(4.1,6.8)+time*vec2(.87,1.7));
    vec2 small=a.yz*.048*(1.0-smoothstep(.34,1.1,lod));
    small+=b.yz*rotation*.029*(1.0-smoothstep(.13,.38,lod));
    small+=d.yz*.019*(1.0-smoothstep(.06,.18,lod));
    vec2 gradient=slope+small*min(1.8,tide.y*4.0);
    vec3 n=normalize(vec3(-gradient.x,1.0,-gradient.y));
    float nv=max(dot(n,v),0.0);
    float nl=max(0.0,dot(n,toSun));
    float sunVisibility=visibility(world,vec3(0,1,0))*cloudShadow(world,toSun);
    vec3 floorPoint=bottom(uv);
    // At a grazing angle far banks are a long way through the water even
    // if they lie just below its surface. Vertical depth alone draws false shelves.
    float thickness=max(0.0,dot(world-floorPoint,v));
    float shoal=exp(-thickness/clarity);
    vec2 refractUV=uv+gradient*.14*min(thickness,.9);
    if (bottom(refractUV).y>world.y) refractUV=uv;
    float bath=noiseD(p*.025+vec2(0,time*.012)).x;
    vec3 body=mix(deep,shallows,min(1.0,shoal+.39*bath*bath));
    vec3 light=atmosphere*.80+sunlight*(nl*.36*sunVisibility);
    vec3 scatter=body*light;
    scatter+=nearby(world,n,v,body,vec3(.021),.22,true);
    vec3 sub=texture(underwater,refractUV).rgb;
    scatter=mix(scatter,sub*mix(vec3(.58,.91,.96),vec3(1),shoal),pow(shoal,2.2)*.85);
    // Project points on the undeformed mirror. The distortion is in camera
    // space (including roll), and weakens as the sample approaches the border.
    vec4 q=viewProjection*vec4(world.x,tide.x,world.z,1);
    vec2 at=q.xy/q.w*.5+.5;
    vec2 projected=(viewProjection*vec4(n-vec3(0,1,0),0)).xy;
    vec2 offset=vec2(projected.x*.29,gradient.y*.46+projected.y*.27);
    offset*=1.0/(1.0+distanceM*.015);
    vec2 reflectUV=clamp(at+offset,vec2(.001),vec2(.999));
    float edges=max(abs(at.x-.5),abs(at.y-.5));
    vec3 reflectionColor=mix(fogColor,texture(planar,reflectUV).rgb,reflection*(1.0-smoothstep(.45,.53,edges)));
    float fres=.035+.86*pow(1.0-nv,4.1);
    vec3 c=mix(scatter,reflectionColor,fres);
    float toward=max(0.0,dot(reflect(-v,n),toSun));
    float sharp=mix(1400.0,92.0,smoothstep(.03,1.0,lod));
    float sparkle=pow(toward,sharp)*(.005*sharp)+.22*pow(toward,42.0);
    c+=sunlight*sunVisibility*sparkle;
    if (foamWidth>0.0) {
        float width=foamWidth*(.68+.58*a.x+.31*sin(time*1.7+p.x*.6+p.y*.3));
        float shore=1.0-smoothstep(0.0,width,thickness);
        float foamMask=smoothstep(.44,.94,shore+b.x*.52+d.x*.38-.29);
        c=mix(c,foam*light,foamMask);
    }
    frag=vec4(aerial(world,v,c),1);
}
