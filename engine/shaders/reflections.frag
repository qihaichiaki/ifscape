#include "reflection_normal.glsl"
#include "reflection_grid.glsl"
layout(std430,binding=3) readonly buffer Intervals { vec2 ranges[]; };
uniform sampler2D radianceMap,normalMap,weightMap;
uniform vec2 viewScale,planes,offset;
uniform mat4 toView;
uniform bool ortho;
uniform vec4 options; // strength, distance, thickness, roughness cutoff
layout(location=0) out vec4 frag;
layout(location=1) out float radiusCode;

float axial(float d) {
    return ortho?mix(planes.x,planes.y,d):planes.x*planes.y/mix(planes.y,planes.x,d);
}
vec3 viewPoint(vec2 pixel,float depth,vec2 size) {
    float z=axial(depth);
    vec2 ray=((pixel-offset)/size*2.0-1.0)*viewScale;
    return vec3(ray*(ortho?1.0:z),-z);
}
vec3 projectPixel(vec3 p,vec2 size) {
    float z=-p.z;
    vec2 ndc=p.xy/(viewScale*(ortho?1.0:z));
    float d=(z-planes.x)/(planes.y-planes.x);
    return vec3((ndc*.5+.5)*size+offset,ortho?d:d*planes.y/z);
}
vec3 viewNormal(ivec2 at) {
    return mat3(toView)*decodeOct(texelFetch(normalMap,at,0).rg);
}
float footprint(float z,vec2 size) {
    return 2.0*viewScale.y*(ortho?1.0:z)/size.y;
}

// Device depth and pixel coordinates interpolate linearly after projection.
// Trace in the major pixel direction and visit a tile exactly to its exit.
// Reconstruct distances only for thickness checks and the final cone.
vec4 traceRay(vec3 p,vec3 n,vec3 ray,vec2 size,float rough,inout float radius) {
    float reach=options.y;
    float bias=max(.001,footprint(-p.z,size)*.4);
    vec3 origin=p+n*bias;
    if (-origin.z<=planes.x) return vec4(0);
    if (ray.z>0.00001) reach=min(reach,(-planes.x-origin.z)/ray.z);
    if (ray.z<-.00001) reach=min(reach,(-planes.y-origin.z)/ray.z);
    if (reach<=0.0) return vec4(0);
    vec3 a=projectPixel(origin,size),b=projectPixel(origin+ray*reach,size);
    vec3 delta=b-a;
    float span=max(abs(delta.x),abs(delta.y));
    if (span<1.5) return vec4(0);
    vec3 stepDir=delta/span;
    vec2 side=step(vec2(0),stepDir.xy);
    vec2 inverseStep=(side*2.0-1.0)/max(abs(stepDir.xy),vec2(.0000001));
    float t=1.1;
    int level=1;
    for (int i=0;i<90;++i) {
        vec3 q=a+stepDir*t;
        if (t>=span || any(lessThan(q.xy,vec2(0))) || any(greaterThanEqual(q.xy,size))) break;
        ivec2 tile=ivec2(q.xy)>>level;
        vec2 edge=(vec2(tile)+side)*float(1<<level);
        vec2 travel=(edge-q.xy)*inverseStep;
        float leave=min(span,t+max(.0,min(travel.x,travel.y)));
        float zEnd=a.z+leave*stepDir.z;
        float nearZ=min(q.z,zEnd),farZ=max(q.z,zEnd);
        vec2 interval;
        if (level>0) interval=ranges[tileAddress(tile,level)];
        else interval=vec2(texelFetch(depthMap,tile,0).r);
        bool possible=interval.x<1.0 && farZ>=interval.x;
        if (possible && nearZ>interval.y)
            possible=axial(nearZ)-axial(interval.y)<options.z;
        if (possible) {
            if (level>0) {
                --level;
                continue;
            }
            float facing=-dot(viewNormal(tile),ray);
            if (facing>.01) {
                float hitT=abs(stepDir.z)>.000000001?clamp((interval.x-a.z)/stepDir.z,t,leave):t;
                vec2 pixel=clamp(a.xy+stepDir.xy*hitT,vec2(tile)+.05,vec2(tile)+.95);
                vec3 hit=viewPoint(pixel,interval.x,size);
                float meters=length(hit-p);
                vec2 uv=pixel/size;
                vec2 margin=min(uv,1.0-uv);
                float depthError=max(0.0,axial(nearZ)-axial(interval.x));
                float weight=smoothstep(0.0,.038,min(margin.x,margin.y));
                weight*=smoothstep(.01,.17,facing)*smoothstep(1.1,4.0,hitT);
                weight*=1.0-smoothstep(.5,1.0,depthError/options.z);
                weight*=1.0-smoothstep(.78,1.0,meters/options.y);
                // Project the angular footprint at the virtual image. This
                // contracts at contact, even on brushed surfaces.
                float virtualDepth=-p.z*(1.0+meters/max(length(p),.001));
                radius=.7*rough*rough*meters/footprint(virtualDepth,size);
                vec3 radiance=textureLod(radianceMap,uv,0.0).rgb;
                return vec4(radiance,weight);
            }
        }
        t=leave+.002;
        level=min(level+1,6);
    }
    return vec4(0);
}
void main() {
    frag=vec4(0);
    radiusCode=0.0;
    ivec2 at=ivec2(gl_FragCoord.xy);
    vec4 response=texelFetch(weightMap,at,0);
    if (response.a>=options.w || max(max(response.r,response.g),response.b)<=.001) return;
    float depth=texelFetch(depthMap,at,0).r;
    if (depth>=1.0) return;
    vec2 size=vec2(textureSize(depthMap,0));
    vec3 p=viewPoint(gl_FragCoord.xy,depth,size),n=viewNormal(at);
    vec3 incident=ortho?vec3(0,0,-1):normalize(p);
    float front=-dot(n,incident);
    if (front<=0.0) return;
    float radius=.17*size.y*response.a*response.a;
    vec4 hit=traceRay(p,n,reflect(incident,n),size,response.a,radius);
    radius=min(radius,.055*size.y)*smoothstep(.075,.15,response.a);
    radiusCode=(1.0+min(254.0,radius*4.0))/255.0;
    float amount=hit.a*options.x*smoothstep(0.0,.08,front);
    amount*=1.0-smoothstep(options.w*.7,options.w,response.a);
    frag=vec4(hit.rgb*amount,amount);
}
