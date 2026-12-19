in vec2 clip;
uniform sampler2D source;
uniform sampler2D bloomMap;
uniform sampler2D depthMap;
uniform sampler2D scatterMap;
uniform bool medium;
uniform vec4 grading;
uniform vec2 occlusion;
uniform vec2 fogRange;
uniform vec2 planes;
uniform vec2 viewScale;
uniform bool ortho;
uniform vec3 sunBeam;
uniform vec4 worldY;
#include "mist.glsl"
out vec4 frag;

float viewDepth(vec2 uv) {
    float d=texture(depthMap,uv).r;
    if (ortho) return mix(planes.x,planes.y,d);
    return (planes.x*planes.y)/mix(planes.y,planes.x,d);
}
vec3 viewPos(vec2 uv) {
    float z=viewDepth(uv);
    return vec3((uv*2.0-1.0)*viewScale*(ortho?1.0:z),-z);
}
// Joint bilateral upsampling keeps a bright beam behind nearby silhouettes.
vec3 mediumLight(vec2 uv) {
    float depth=log2(1.0+viewDepth(uv))/log2(1.0+planes.y);
    ivec2 size=textureSize(scatterMap,0);
    vec2 center=uv*vec2(size)-.5;
    ivec2 first=ivec2(floor(center));
    vec3 color=vec3(0);
    float total=0.0;
    for (int j=-1;j<=2;++j) for (int i=-1;i<=2;++i) {
        ivec2 at=first+ivec2(i,j);
        vec4 s=texelFetch(scatterMap,clamp(at,ivec2(0),size-1),0);
        vec2 delta=vec2(at)-center;
        float z=(s.a-depth)*94.0;
        float weight=exp2(-dot(delta,delta)-z*z);
        color+=s.rgb*weight;
        total+=weight;
    }
    return color/max(.001,total);
}
float obscurance(vec2 uv) {
    vec3 p=viewPos(uv);
    vec2 px=1.0/vec2(textureSize(depthMap,0));
    float scale=ortho?1.0:-p.z;
    vec2 disc=.5*occlusion.y/(viewScale*scale);
    float radius=disc.y/px.y;
    // Fog already replaced distant geometry with the sky boundary. Avoid
    // reintroducing its silhouette by darkening the composited haze.
    float fog=clamp((length(p)-fogRange.x)/(fogRange.y-fogRange.x),0.0,1.0);
    if (-p.z>=planes.y*.999 || fog>=1.0 || radius<1.5) return 0.0;
    // At silhouettes use the shorter depth difference on each axis.
    vec3 a=p-viewPos(uv-vec2(px.x,0)), b=viewPos(uv+vec2(px.x,0))-p;
    vec3 d=p-viewPos(uv-vec2(0,px.y)), e=viewPos(uv+vec2(0,px.y))-p;
    vec3 n=cross(abs(a.z)<abs(b.z)?a:b,abs(d.z)<abs(e.z)?d:e);
    n*=inversesqrt(max(dot(n,n),1e-20));
    float sum=0.0;
    vec2 direction=vec2(.6,.8);
    float rr=occlusion.y*occlusion.y;
    for (int i=0;i<12;++i) {
        float r=(float(i)+.65)/12.0;
        vec2 at=uv+round(max(disc*r,px)*direction/px)*px;
        vec3 v=viewPos(at)-p;
        float dist2=dot(v,v);
        float facing=max(0.0,dot(n,v)*inversesqrt(max(.0000001,dist2))-.08);
        sum+=facing*max(0.0,1.0-dist2/rr);
        direction=mat2(-.737369,.67549,-.67549,-.737369)*direction;
    }
    float ao=min(.78,sum*(2.65/12.0))*smoothstep(1.5,5.0,radius)*(1.0-smoothstep(.045,1.0,fog));
    if (mistProfile.x<=0.0) return ao;
    float originY=worldY.w+(ortho?dot(p.xy,worldY.xy):0.0);
    return ao*mistTransmission(originY,dot(worldY,vec4(p,1)),ortho?-p.z:length(p));
}
// A linear midrange keeps authored hues stable. Compress highlights by peak
// channel, then gradually let very bright emitters tend towards white.
vec3 tone(vec3 x) {
    float peak=max(x.r,max(x.g,x.b));
    const float start=.63;
    if (peak<=start) return x;
    float h=peak-start;
    float mapped=start+h*(1.0-start)/(1.0-start+h);
    vec3 scaled=x*(mapped/peak);
    return mix(scaled,vec3(mapped),h/(h+4.0));
}
vec3 toScreen(vec3 c) {
    return mix(12.92*c,1.055*pow(max(c,vec3(0)),vec3(1.0/2.4))-.055,greaterThan(c,vec3(.0031308)));
}
void main() {
    vec2 uv=clip*.5+.5;
    vec3 c=texture(source,uv).rgb;
    if (occlusion.x>0.0) c*=1.0-obscurance(uv)*occlusion.x;
    if (medium) c+=mediumLight(uv);
    c+=texture(bloomMap,uv).rgb*grading.y;
    if (sunBeam.z>0.0) {
        vec2 ray=sunBeam.xy-uv;
        float jitter=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))));
        vec3 light=vec3(0);
        for (int i=0;i<24;++i) {
            float t=(float(i)+jitter)/24.0;
            vec2 at=uv+ray*(.91*t);
            vec3 s=texture(source,at).rgb;
            float intensity=dot(s,vec3(.25,.64,.11));
            if (texture(depthMap,at).r>.999999)
                light+=min(vec3(3),s)*smoothstep(.62,1.52,intensity)*(1.0-.75*t);
        }
        float dist=length(ray*vec2(viewScale.x/viewScale.y,1.0));
        c+=sunBeam.z*light*(.075/24.0)/(dist*dist+.14);
    }
    c*=grading.x*(1.0-grading.z*smoothstep(.28,1.85,dot(clip,clip)));
    float l=dot(c,vec3(.2126,.7152,.0722));
    c=tone(max(vec3(0),mix(vec3(l),c,grading.w)));
    float dither=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))-.5;
    frag=vec4(toScreen(c)+dither/255.0,1.0);
}
