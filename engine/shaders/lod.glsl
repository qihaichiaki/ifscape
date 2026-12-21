// Signed coverage shared by the forward and shadow passes. The same pixel
// belongs to exactly one LOD, independent of submission order and depth.
flat in float lodWeight;
float coverageThreshold(uvec2 p) {
    uint rank=0u;
    for (uint bit=0u;bit<3u;++bit) {
        uvec2 pair=(p>>bit)&uvec2(1u);
        rank=4u*rank+2u*(pair.x^pair.y)+pair.y;
    }
    return (float(rank)+.5)/64.0;
}
bool lodVisible() {
    if (lodWeight>=1.0) return true;
    float threshold=coverageThreshold(uvec2(gl_FragCoord.xy));
    return lodWeight<0.0 ? threshold>=-lodWeight : threshold<lodWeight;
}
uniform vec4 cutaway, cutawaySize;
float nearCoverage(vec3 view,vec3 point,float range) {
    vec3 delta=point-view;
    float d2=dot(delta,delta);
    float coverage=range<=0.0 ? 1.0+range : smoothstep(.5,1.0,sqrt(d2)/range);
    if (cutaway.w>0.0 && d2<cutawaySize.z) {
        float d=sqrt(max(d2,1.e-10));
        vec3 ray=delta/d, axis=cutaway.xyz;
        float h=cutawaySize.x;
        axis.y+=clamp((ray.y*dot(ray,axis)-axis.y)/max(1.e-5,1.0-ray.y*ray.y),-h,h);
        float along=dot(ray,axis);
        if (along>d) {
            float t=d/along;
            float inner=cutaway.w*mix(.76,1.0,t);
            float clear=1.0-smoothstep(inner,inner+cutawaySize.y,length(axis*t-delta));
            coverage=min(coverage,1.0-clear*smoothstep(.005,.125,along-d));
        }
    }
    return coverage;
}
bool nearVisible(vec3 view,vec3 point,float range) {
    return (range==0.0 && cutaway.w==0.0) ||
           nearCoverage(view,point,range)>=coverageThreshold(uvec2(gl_FragCoord.yx));
}
