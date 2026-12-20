// Single scattering by the local lights in a participating medium. Rays
// stop at opaque depth. The phase curve favors looking toward a lamp.
in vec2 clip;
out vec4 frag;
uniform sampler2D depthMap;
uniform mat4 inverseVP;
uniform vec3 eye;
uniform vec2 planes;
uniform vec2 extinction;
uniform bool ortho;
uniform vec4 lamps[32];
uniform int lampCount;
#include "project.glsl"
#include "mist.glsl"

bool interval(float a,float b,inout vec2 segment) {
    if (abs(b)<1.e-7) return a>=0.0;
    float t=-a/b;
    if (b>0.0) segment.x=max(segment.x,t);
    else segment.y=min(segment.y,t);
    return segment.x<segment.y;
}
bool frustum(mat4 vp,vec3 start,vec3 direction,inout vec2 segment) {
    vec4 a=vp*vec4(start,1);
    vec4 b=vp*vec4(direction,0);
    // Clip before sampling. A tiny beam may occupy only a few centimeters
    // of the ray through a large room.
    return interval(a.w+a.x,b.w+b.x,segment) && interval(a.w-a.x,b.w-b.x,segment)
        && interval(a.w+a.y,b.w+b.y,segment) && interval(a.w-a.y,b.w-b.y,segment)
        && interval(a.w+a.z,b.w+b.z,segment);
}
vec3 traceLamp(vec3 start,vec3 ray,float limit,int index,float jitter) {
    vec4 sphere=lamps[index];
    vec3 delta=sphere.xyz-start;
    float along=dot(delta,ray);
    vec3 side=delta-ray*along;
    float radial2=dot(side,side);
    float span=sphere.w*sphere.w-radial2;
    if (span<=0.0) return vec3(0);
    vec2 segment=vec2(max(0.0,along-sqrt(span)),min(limit,along+sqrt(span)));
    if (segment.x>=segment.y) return vec3(0);
    vec4 layer=lamps[index+3];
    if (layer.x>=0.0 && !frustum(spotMatrix[int(layer.x)],start,ray,segment)) return vec3(0);
    vec4 energy=lamps[index+1];
    vec4 axis=lamps[index+2];
    // Equiangular integration around the closest approach. The Jacobian
    // cancels the inverse-square attenuation (including finite bulb radius).
    float radial=sqrt(radial2+.04);
    vec2 angle=atan((segment-along)/radial);
    int steps=layer.z>=0.0?28:(energy.w> -1.0?16:8);
    float stepAngle=(angle.y-angle.x)/float(steps);
    vec3 sum=vec3(0);
    for (int i=0;i<28;++i) {
        if (i>=steps) break;
        float d=radial*tan(angle.x+(float(i)+jitter)*stepAngle);
        float t=along+d;
        float dd=radial2+d*d;
        float u=dd/(sphere.w*sphere.w);
        vec3 l=(side-ray*d)*inversesqrt(max(dd,.00001));
        float power=1.0-u*u;
        power*=power;
        if (energy.w> -1.0) power*=smoothstep(energy.w,max(energy.w+.00001,axis.w),dot(-l,axis.xyz));
        if (power<=0.0) continue;
        vec3 f=projected(layer,start+t*ray,vec3(0),0.0,true,true,vec3(0),vec3(0));
#ifdef IFSCAPE_GPU_GRID
        if (energy.w< -2.5)
            f=vec3(pointVisibility(layer,ray*d-side,vec3(0),0.0,true));
#endif
        float phase=1.0-.43*dot(ray,l);
        float distanceLoss=clamp(t*extinction.x+extinction.y,0.0,1.0);
        float transmission=1.0-distanceLoss;
        if (mistProfile.x>0.0) transmission*=mistTransmission(start.y,start.y+t*ray.y,t);
        sum+=f*(transmission*power/(phase*phase));
    }
    return energy.rgb*sum*(.06486*stepAngle/radial);
}
void main() {
    float depth=texture(depthMap,clip*.5+.5).r;
    float linearDepth=ortho?mix(planes.x,planes.y,depth):(planes.x*planes.y)/mix(planes.y,planes.x,depth);
    vec4 relative=inverseVP*vec4(clip,depth*2.0-1.0,1.0);
    vec3 offset=relative.xyz/relative.w;
    vec3 nearPoint=vec3(0);
    if (ortho) {
        vec4 front=inverseVP*vec4(clip,-1.0,1.0);
        nearPoint=front.xyz/front.w;
    }
    float lengthToSurface=length(offset-nearPoint);
    vec3 ray=(offset-nearPoint)/max(.00001,lengthToSurface);
    float jitter=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))));
    vec3 color=vec3(0);
    for (int i=0;i<8;++i) {
        if (i>=lampCount) break;
        color+=traceLamp(eye+nearPoint,ray,lengthToSurface,i*4,jitter);
    }
    frag=vec4(min(color,vec3(128)),log2(1.0+linearDepth)/log2(1.0+planes.y));
}
