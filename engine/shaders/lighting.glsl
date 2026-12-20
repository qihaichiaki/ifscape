uniform sampler2DArrayShadow shadowMap;
uniform highp sampler2DArray shadowDepth;
uniform float angularRadius;
uniform mat4 shadowMatrices[3];
uniform int cascadeCount;
#ifdef IFSCAPE_GPU_GRID
layout(std430,binding=0) readonly buffer Sources { vec4 objects[]; };
layout(std430,binding=1) readonly buffer ComputedGrid { uint cell[]; };
#else
uniform sampler2D lightGrid;
#endif
uniform vec2 gridScale;
uniform int localLights;
uniform int indirectShadows;
uniform vec3 eye;
uniform vec3 toSun;
uniform vec3 sunlight;
uniform vec3 atmosphere;
uniform vec3 ground;
uniform vec3 fogColor;
uniform vec2 fogRange;
uniform float haze;
#include "horizon.glsl"
#include "mist.glsl"
#include "project.glsl"
const float PI=3.14159265359;

float contactShadow(vec3 p,float layer,vec2 texel,vec2 slope,float bias) {
    // Search a sparse disk for surfaces between the receiver and the light.
    // Depth is normalized to four cascade widths. Receiver-plane correction
    // keeps a sloping surface from counting as its own occluder.
    const mat2 turn=mat2(-.737369,.67549,-.67549,-.737369);
    float search=min(.013,angularRadius*.54);
    vec2 q=vec2(.72,.69);
    float weight=0.0;
    float mean=0.0;
    for (int i=0;i<11;++i) {
        float t=float(i)*.10;
        vec2 offset=q*(search*t*t);
        float z=textureLod(shadowDepth,vec3(p.xy+offset,layer),0.0).r;
        float delta=p.z+dot(offset,slope)-z;
        float w=smoothstep(1.5*bias,3.0*bias,delta);
        mean+=w*delta;
        weight+=w;
        q=turn*q;
    }
    float radius=clamp((mean/max(weight,.0001))*4.0*angularRadius,1.39*texel.x,.021);
    if (weight<.01) return texture(shadowMap,vec4(p.xy,layer,p.z-bias));
    float sum=0.0;
    float jitter=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))));
    q=vec2(cos(3.14159*jitter),sin(3.14159*jitter));
    for (int i=0;i<20;++i) {
        vec2 offset=q*(radius*sqrt((float(i)+.5)/20.0));
        float depth=p.z+dot(offset,slope)-bias;
        sum+=texture(shadowMap,vec4(p.xy+offset,layer,depth));
        q=turn*q;
    }
    return sum*.05;
}
float visibility(vec3 point,vec3 normal) {
    float nl=dot(normal,toSun);
    if (nl<=0.0) return 1.0;
    vec2 texel=1.0/vec2(textureSize(shadowMap,0).xy);
    float weight=1.0;
    float value=0.0;
    for (int layer=0;layer<3;++layer) {
        if (layer>=cascadeCount || weight<.0001) break;
        vec3 p=(shadowMatrices[layer]*vec4(point,1.0)).xyz*.5+.5;
        float edge=max(abs(p.x-.5),abs(p.y-.5));
        if (p.z<=0.0 || p.z>=1.0 || edge>=.499) continue;
        float bias=max(.00005,.00037*(1.0-nl));
        float vis=0.0;
        if (angularRadius>.0001) {
            vec3 h=mat3(shadowMatrices[layer])*normal;
            vec2 slope=clamp(-h.xy/(16.0*min(-1.e-8,h.z)),vec2(-2.0),vec2(2.0));
            vis=contactShadow(p,float(layer),texel,slope,bias);
        } else {
            for (int y=-1;y<=1;++y) for (int x=-1;x<=1;++x) {
                vec2 q=p.xy+texel*vec2(x,y);
                vis+=texture(shadowMap,vec4(q,float(layer),p.z-bias));
            }
            vis/=9.0;
        }
        float t=weight*(1.0-smoothstep(.415,.498,edge));
        value+=vis*t;
        weight-=t;
    }
    return value+weight;
}
vec3 fresnel(vec3 f0,float cosine) {
    float f=clamp(1.0-cosine,0.0,1.0);
    return mix(f0,vec3(1),f*f*f*f*f);
}
vec3 lighting(vec3 n,vec3 v,vec3 l,vec3 diffuse,vec3 f0,float rough) {
    float nl=clamp(dot(n,l),0.0,1.0);
#ifdef IFSCAPE_DIFFUSE_CAPTURE
    return diffuse*(.96/PI)*nl;
#else
    if (nl<=0.0) return vec3(0);
    vec3 h=normalize(v+l);
    float nv=max(dot(n,v),.0001);
    float nh=clamp(dot(n,h),0.0,1.0);
    vec3 f=fresnel(f0,dot(v,h));
    float a=rough*rough;
    float a2=a*a;
    float denom=nh*nh*(a2-1.0)+1.0;
    float distribution=a2/max(PI*denom*denom,1.e-9);
    float lv=nl*sqrt(nv*nv*(1.0-a2)+a2);
    float ll=nv*sqrt(nl*nl*(1.0-a2)+a2);
    float smith=.5/max(.0001,lv+ll);
    return ((1.0-f)*diffuse/PI+f*(distribution*smith))*nl;
#endif
}
#ifdef IFSCAPE_GPU_GRID
const int clusterCount=32*18*48;
vec4 recordAt(int row,int i) {
    return objects[6*row+i];
}
int clusterList(int bank) {
    ivec2 tile=clamp(ivec2(gl_FragCoord.xy*gridScale),ivec2(0),ivec2(31,17));
    int slice=min(47,int(log2(1.0+1.0/gl_FragCoord.w)*4.0));
    return tile.x+32*(tile.y+18*slice)+(1+min(localLights,64))*clusterCount*bank;
}
int lightAt(int header,int i,inout ivec4 pairs) {
    return int(cell[header+(i+1)*clusterCount]);
}
int listLength(int header) {
    return int(cell[header]);
}
#else
vec4 recordAt(int row,int i) {
    return texelFetch(lightGrid,ivec2((row%32)*4+i,row/32),0);
}
// Each nonnegative header stores two one-based ids. Negative headers
// encode the address and length of a packed list, including ids 512,1024.
vec4 gridTexel(int i) {
    return texelFetch(lightGrid,ivec2(i&127,i>>7),0);
}
int clusterList(int bank) {
    ivec2 tile=clamp(ivec2(gl_FragCoord.xy*gridScale),ivec2(0),ivec2(31,17));
    int slice=min(47,int(log2(1.0+1.0/gl_FragCoord.w)*4.0));
    int index=tile.x+32*(tile.y+18*(slice+48*bank));
    return int(gridTexel(4096+(index>>2))[index&3]);
}
int lightAt(int header,int i,inout ivec4 pairs) {
    if ((i&7)==0) pairs=header>=0 ? ivec4(header,0,0,0) : ivec4(gridTexel((-header>>4)+(i>>3)));
    int pair=pairs[(i>>1)&3];
    return ((pair>>((i&1)*11))&2047)-1;
}
int listLength(int header) {
    return header>=0?(header==0?0:2):1+(-header&15);
}
#endif
// Approximate the blocked projected solid angle using the closest sphere
// along each posed capsule. Fade the small tail before its cluster bound.
float indirectVisibility(vec3 point,vec3 n) {
    if (indirectShadows==0) return 1.0;
    int header=clusterList(1);
    float value=1.0;
    ivec4 pairs=ivec4(0);
    int count=listLength(header);
    for (int i=0;i<count;++i) {
        int id=lightAt(header,i,pairs);
        if (id<0) return value;
        vec4 a=recordAt(id,0),b=recordAt(id,1);
        vec3 axis=b.xyz-a.xyz;
        float t=clamp(dot(point-a.xyz,axis)/max(dot(axis,axis),.000001),0.0,1.0);
        vec3 delta=a.xyz+axis*t-point;
        float rr=a.w*a.w,dd=dot(delta,delta);
        if (dd>=25.0*rr) continue;
        float ratio=min(1.0,rr/max(dd,.000001));
        float cosine=clamp(dot(delta,n)*inversesqrt(max(dd,.000001)),0.0,1.0);
        value*=1.0-b.w*ratio*cosine*(1.0-smoothstep(12.0*rr,25.0*rr,dd));
    }
    return value;
}
vec3 nearby(vec3 point,vec3 n,vec3 v,vec3 diffuse,vec3 f0,float rough,bool receives) {
    vec3 light=vec3(0);
    if (localLights==0) return light;
    vec3 dx=dFdx(point),dy=dFdy(point);
    int header=clusterList(0);
    ivec4 pairs=ivec4(0);
    int count=listLength(header);
    for (int i=0;i<count;++i) {
        int id=lightAt(header,i,pairs);
        if (id<0) return light;
        vec4 pr=recordAt(id,0);
        vec3 delta=pr.xyz-point;
        float dd=dot(delta,delta);
        float u=dd/(pr.w*pr.w);
        if (u>=1.0 || dot(delta,n)<=0.0) continue;
        vec3 l=delta*inversesqrt(max(dd,.00001));
        vec4 energy=recordAt(id,1);
        float falloff=(1.0-u*u);
        float strength=falloff*falloff/(.04+dd);
        if (energy.w> -1.0) {
            vec4 axis=recordAt(id,2);
            strength*=smoothstep(energy.w,max(energy.w+.00001,axis.w),dot(-l,axis.xyz));
            if (strength<=0.0) continue;
            energy.rgb*=projected(recordAt(id,3),point,n,dot(l,n),receives,false,dx,dy);
        }
#ifdef IFSCAPE_GPU_GRID
        else if (receives && energy.w< -2.5)
            energy.rgb*=pointVisibility(recordAt(id,3),-delta,n,dot(l,n),false);
#endif
        light+=lighting(n,v,l,diffuse,f0,rough)*energy.rgb*strength;
    }
    return light;
}
#ifdef IFSCAPE_REFLECTIONS
float reflectionTransmission=1.0;
#endif
vec3 distanceFog(vec3 point,vec3 v,vec3 c) {
    float distanceToEye=length(eye-point);
    float d=clamp((distanceToEye-fogRange.x)/(fogRange.y-fogRange.x),0.0,1.0);
    if (d==0.0) return c;
    float t=smoothstep(.045,1.0,d);
#ifdef IFSCAPE_REFLECTIONS
    reflectionTransmission*=1.0-t;
#endif
    if (haze==0.0) return mix(c,fogColor,t);
    vec3 boundary=airLight(-v,toSun,sunlight,fogColor,haze);
    float forward=pow(clamp(dot(-v,toSun),0.0,1.0),8.0);
    vec3 mist=mix(atmosphere*.27+sky*.13,boundary,.12+.28*forward);
    // Aerial perspective builds up in depth. The second term gradually
    // brings distant objects into the same gradient as the sky behind them.
    float air=1.0-exp(-d*haze*(.8+.54*forward));
#ifdef IFSCAPE_REFLECTIONS
    reflectionTransmission*=1.0-air;
#endif
    return mix(mix(c,mist,air),mix(mist,boundary,t*t),t);
}
vec3 aerial(vec3 point,vec3 v,vec3 c) {
    vec3 lit=distanceFog(point,v,c);
    if (mistProfile.x<=0.0) return lit;
    vec3 origin=mistStart(eye,point);
    vec3 offset=point-origin;
    float span=length(offset);
#ifdef IFSCAPE_REFLECTIONS
    reflectionTransmission*=mistVisibility(origin,offset/max(1.e-6,span),span);
#endif
    return heightFog(origin,offset/max(1.e-6,span),span,lit,toSun,sunlight);
}
