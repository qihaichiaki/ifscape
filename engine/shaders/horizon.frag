// View-space horizon integral over paired directions. See Jimenez et al.,
// Practical Real-Time Strategies for Accurate Indirect Occlusion, sections 2-3.
#include "view_depth.glsl"
uniform float phase;
layout(location=0) out float result;
const float pi=3.14159265;
const int slices=4;
const int steps=5;
float sampleHorizon(ivec2 at,ivec2 size,vec2 pixel,vec3 p,vec3 view,float baseline,float bias) {
    if (any(lessThan(at,ivec2(0))) || any(greaterThanEqual(at,size))) return baseline;
    float d=texelFetch(depthMap,at,0).r;
    if (d>=1.0) return baseline;
    vec3 direction=point(at,d,pixel)-p;
    float r2=dot(direction,direction);
    float weight=1.0-smoothstep(.12,1.0,r2/(radius*radius));
    float cosine=(dot(direction,view)-bias)*inversesqrt(max(1e-10,r2));
    return mix(baseline,cosine,weight);
}
void main() {
    ivec2 origin=ivec2(gl_FragCoord.xy), size=textureSize(depthMap,0);
    float depth=texelFetch(depthMap,origin,0).r;
    result=0.0;
    if (depth>=1.0) return;
    vec2 pixel=1.0/vec2(size);
    vec3 p=point(origin,depth,pixel);
    float width=footprint(p,pixel);
    float reach=min(radius/width,124.0);
    if (reach<1.2) return;
    vec3 view=ortho?vec3(0,0,1):normalize(-p);
    vec3 n=surfaceNormal(origin);
    float angleNoise=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715)))+phase*.618034);
    float stepNoise=fract(dot(gl_FragCoord.xy,vec2(.754878,.569840))+phase*.414214);
    float loss=0.0,energy=0.0;
    float bias=min(.045*radius,.22*width+.0004);
    for (int i=0;i<slices;++i) {
        float angle=(float(i)+angleNoise)*(pi/float(slices));
        vec2 axis=vec2(cos(angle),sin(angle));
        vec3 t=normalize(vec3(axis,0)-view*dot(axis,view.xy));
        // Project the normal onto this slice. Integrate only the interval
        // above the tangent plane, even on surfaces viewed nearly edge on.
        vec2 projected=vec2(max(dot(n,view),.0001),dot(n,t));
        float weight=length(projected);
        float c=projected.x/weight,s=projected.y/weight;
        float gamma=asin(clamp(s,-1.0,1.0));
        float right=-s,left=s;
        float scroll=fract(stepNoise+.37*float(i));
        for (int j=0;j<steps;++j) {
            float stepAt=(float(j)+.28+.72*scroll)/float(steps);
            ivec2 delta=ivec2(round(axis*(1.0+(reach-1.0)*stepAt*stepAt)));
            right=max(right,sampleHorizon(origin+delta,size,pixel,p,view,-s,bias));
            left=max(left,sampleHorizon(origin-delta,size,pixel,p,view,s,bias));
        }
        // Subtract the analytic visible arc from its unoccluded value.
        vec2 h=clamp(vec2(right,left),vec2(-1),vec2(1));
        vec2 arc=asin(h)+h*sqrt(max(vec2(0),1.0-h*h));
        float blocked=.5*(c*dot(h,h)+s*(2.0*gamma+arc.x-arc.y));
        loss+=weight*max(0.0,blocked);
        energy+=weight*(c+s*gamma);
    }
    result=clamp(loss/max(.001,energy),0.0,1.0)*smoothstep(1.2,4.0,reach);
}
