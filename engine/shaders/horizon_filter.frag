#include "view_depth.glsl"
uniform sampler2D ambient;
layout(location=0) out float result;
void main() {
    ivec2 origin=ivec2(gl_FragCoord.xy), size=textureSize(depthMap,0);
    float depth=texelFetch(depthMap,origin,0).r;
    result=0.0;
    if (depth>=1.0) return;
    vec2 pixel=1.0/vec2(size);
    vec3 p=point(origin,depth,pixel);
    vec3 n=surfaceNormal(origin);
    // Measure distance from the local plane, not axial depth alone. Slopes
    // should smooth together without crossing corners or silhouettes.
    float scale=1.0/max(.0001,min(radius*.12,footprint(p,pixel)*2.0));
    float value=0.0,total=0.0;
    for (int j=-1;j<=1;++j) for (int i=-1;i<=1;++i) {
        ivec2 at=clamp(origin+ivec2(i,j),ivec2(0),size-1);
        float d=texelFetch(depthMap,at,0).r;
        if (d>=1.0) continue;
        float facing=max(0.0,dot(n,surfaceNormal(at)));
        float plane=dot(point(at,d,pixel)-p,n)*scale;
        float w=exp2(-.64*float(i*i+j*j)-plane*plane)*facing*facing;
        value+=w*texelFetch(ambient,at,0).r;
        total+=w;
    }
    result=value/max(.001,total);
}
