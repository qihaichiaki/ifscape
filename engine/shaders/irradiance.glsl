// A visibility-aware interpolant over baked, world-space diffuse irradiance.
// Both the distance and its second moment are normalized to one cell diagonal
// times 1.25. The eight neighbours need no per-fragment texture units.
#ifdef IFSCAPE_IRRADIANCE
struct FieldSample {
    vec4 sh[9];
    uint visibility[256];
};
layout(std430,binding=2) readonly buffer BakedLight { FieldSample fieldData[]; };
uniform vec3 fieldOrigin,fieldSpacing,fieldDimensions;
uniform vec4 fieldSettings; // blend, intensity, normal bias in cells, inverse distance range

vec2 moment(int point,ivec2 q) {
    // The adjacent octahedron continues across an edge with the other
    // coordinate reversed. Wrap both axes at a corner.
    if (q.x<0 || q.x>15) q=ivec2(clamp(q.x,0,15),15-q.y);
    if (q.y<0 || q.y>15) q=ivec2(15-q.x,clamp(q.y,0,15));
    return unpackUnorm2x16(fieldData[point].visibility[q.y*16+q.x]);
}
vec2 depthMoments(int point,vec3 ray) {
    vec2 uv=ray.xy/max(dot(abs(ray),vec3(1)),1.e-6);
    if (ray.z<0.0) uv=(1.0-abs(uv.yx))*mix(vec2(-1),vec2(1),greaterThanEqual(uv,vec2(0)));
    vec2 st=uv*8.0+7.5;
    ivec2 p=ivec2(floor(st));
    vec2 f=fract(st);
    return mix(mix(moment(point,p),moment(point,p+ivec2(1,0)),f.x),
               mix(moment(point,p+ivec2(0,1)),moment(point,p+ivec2(1)),f.x),f.y);
}
vec3 sampleFieldSH(int i,vec3 n) {
    vec3 diffuse=fieldData[i].sh[0].rgb+
        fieldData[i].sh[1].rgb*n.y+fieldData[i].sh[2].rgb*n.z+fieldData[i].sh[3].rgb*n.x+
        fieldData[i].sh[4].rgb*(n.x*n.y)+fieldData[i].sh[5].rgb*(n.y*n.z)+
        fieldData[i].sh[6].rgb*(3.0*n.z*n.z-1.0)+fieldData[i].sh[7].rgb*(n.z*n.x)+
        fieldData[i].sh[8].rgb*(n.x*n.x-n.y*n.y);
    return max(diffuse,vec3(0));
}
vec4 fieldDiffuse(vec3 position,vec3 n,vec3 surface) {
    if (fieldSettings.x<=0.0) return vec4(0);
    vec3 last=fieldDimensions-1.0;
    vec3 query=position-fieldOrigin;
    vec3 edge=max(-query/fieldSpacing,query/fieldSpacing-last);
    float fade=1.0-smoothstep(.5,1.0,max(edge.x,max(edge.y,edge.z)));
    if (fade<=0.0) return vec4(0);
    float unit=min(fieldSpacing.x,min(fieldSpacing.y,fieldSpacing.z));
    // At the outside of a closed room all nearby probes can lie behind
    // the receiver. Renormalizing their small visibility weights would
    // project the indoor lighting through the roof. Fade to the ambient
    // fallback according to the available front half-space. Use the
    // unperturbed normal so a normal map cannot reopen the boundary.
    vec3 corner=clamp(query+sign(surface)*fieldSpacing,vec3(0),last*fieldSpacing);
    float support=dot(corner-query,surface);
    fade*=smoothstep(-.3*dot(abs(surface),fieldSpacing),0.0,support);
    if (fade<=0.0) return vec4(0);
    query+=surface*(unit*fieldSettings.z);
    vec3 g=clamp(query/fieldSpacing,vec3(0),last);
    vec3 base=floor(g), f=g-base;
    float sum=0.0;
    vec3 rgb=vec3(0);
    for (int k=0;k<8;++k) {
        vec3 step3=vec3(k&1,(k>>1)&1,k>>2);
        vec3 weights=mix(1.0-f,f,step3);
        float w=weights.x*weights.y*weights.z;
        if (w<=0.0) continue;
        vec3 point=base+step3;
        int i=int(point.x+fieldDimensions.x*(point.y+fieldDimensions.y*point.z));
        if(fieldData[i].sh[6].w>0.0) continue;
        vec3 correction=vec3(fieldData[i].sh[3].w,fieldData[i].sh[4].w,fieldData[i].sh[5].w);
        vec3 delta=query-point*fieldSpacing-correction;
        float d=length(delta);
        vec3 direction=delta/max(d,1.e-5);
        vec2 m=depthMoments(i,direction);
        float beyond=max(d*fieldSettings.w-m.x-.005,0.0);
        float variance=max(.00003,m.y-m.x*m.x);
        float visibility=variance/(variance+beyond*beyond);
        float facing=.5-.5*dot(n,direction);
        w*=(.08+facing*facing)*visibility*visibility*visibility;
        rgb+=w*sampleFieldSH(i,n);
        sum+=w;
    }
    // Do not normalize fully occluded neighbours back to full brightness.
    return vec4(rgb*(fieldSettings.y/max(sum,.001)),fieldSettings.x*fade);
}
#else
vec4 fieldDiffuse(vec3 position,vec3 n,vec3 surface) { return vec4(0); }
#endif
