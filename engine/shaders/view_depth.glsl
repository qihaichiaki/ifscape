uniform sampler2D normalMap;
uniform sampler2D depthMap;
uniform vec2 viewScale;
uniform vec2 planes;
uniform vec2 offset;
uniform bool ortho;
uniform float radius;
float axial(float d) {
    return ortho?mix(planes.x,planes.y,d):planes.x*planes.y/mix(planes.y,planes.x,d);
}
vec3 point(ivec2 at,float d,vec2 pixel) {
    float z=axial(d);
    vec2 ray=((vec2(at)+.5-offset)*pixel*2.0-1.0)*viewScale;
    return vec3(ray*(ortho?1.0:z),-z);
}
vec3 surfaceNormal(ivec2 at) {
    return normalize(texelFetch(normalMap,at,0).rgb*2.0-1.0);
}
float footprint(vec3 p,vec2 pixel) {
    return 2.0*viewScale.y*pixel.y*(ortho?1.0:-p.z);
}
