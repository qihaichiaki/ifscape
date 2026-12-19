// Exponential extinction with world height. Integrating from the denser
// endpoint keeps the exponential non-positive, including for downhill rays.
uniform vec4 mistProfile; // extinction, base Y, reciprocal half-height, far limit
uniform vec4 mistTint;    // in-scattered light and forward lobe strength
uniform vec4 mistPlane;   // reflected rays only traverse the visible half-space
uniform vec3 mistAxis;    // unit forward for orthographic, zero for perspective
float mistTransmission(float startY,float endY,float span) {
    if (mistProfile.x<=0.0 || span<=0.0) return 1.0;
    float base=(mistProfile.y-min(startY,endY))*mistProfile.z;
    float h=abs(endY-startY)*(.69314718*mistProfile.z);
    // The series avoids cancellation on near-horizontal rays.
    float ratio=h<.013?1.0-h*(.5-h*.16666667):(1.0-exp(-h))/h;
    float depth=mistProfile.x*span*ratio*exp2(clamp(base,-80.0,60.0));
    return exp(-min(80.0,depth));
}
float mistVisibility(vec3 origin,vec3 ray,float span) {
    float end=min(span,mistProfile.w);
    float fromPlane=dot(mistPlane,vec4(origin,1));
    float start=0.0;
    if (fromPlane<0.0) {
        // The main view already integrates from the eye to the mirror.
        float slope=dot(mistPlane.xyz,ray);
        if (slope<=0.0) return 1.0;
        start=min(-fromPlane/slope,end);
    }
    return mistTransmission(origin.y+ray.y*start,origin.y+ray.y*end,end-start);
}
vec3 mistStart(vec3 camera,vec3 p) {
    if (dot(mistAxis,mistAxis)<.5) return camera;
    return p-mistAxis*dot(p-camera,mistAxis);
}
vec3 heightFog(vec3 origin,vec3 ray,float span,vec3 lit,vec3 sunDir,vec3 sunlight) {
    float visibility=mistVisibility(origin,ray,span);
    float lobe=pow(clamp(dot(ray,sunDir),0.0,1.0),12.0);
    vec3 light=mistTint.rgb+sunlight*(mistTint.w*lobe);
    return mix(light,lit,visibility);
}
