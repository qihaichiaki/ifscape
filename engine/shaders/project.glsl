uniform highp sampler2DArrayShadow spotDepth;
uniform highp sampler2DArray spotCookie;
uniform mat4 spotMatrix[8];

float localVisibility(vec2 uv,float slice,float depth) {
    vec2 r=vec2(.68)/vec2(textureSize(spotDepth,0).xy);
    float visibility=0.0;
    visibility+=texture(spotDepth,vec4(uv+r,slice,depth));
    visibility+=texture(spotDepth,vec4(uv+vec2(r.x,-r.y),slice,depth));
    visibility+=texture(spotDepth,vec4(uv+vec2(-r.x,r.y),slice,depth));
    visibility+=texture(spotDepth,vec4(uv-r,slice,depth));
    return visibility*.25;
}

#ifdef IFSCAPE_GPU_GRID
// Four 512 px faces per array layer. Select the face *after* the world
// normal offset. Its four-texel gutter includes the adjacent view so a
// bilinear comparison cannot sample a different lamp across a cube seam.
float pointVisibility(vec4 layer,vec3 d,vec3 normal,float nl,bool volume) {
    float edge=float(textureSize(spotDepth,0).x)*.5;
    vec3 a=abs(d);
    if (!volume) {
        float texel=2.0*max(a.x,max(a.y,a.z))/(edge-8.0);
        d+=normal*texel*(.35+1.2*sqrt(max(0.0,1.0-nl*nl)));
        a=abs(d);
    }
    float forward=max(a.x,max(a.y,a.z));
    if (forward<=.000001) return 1.0;
    float depth=layer.z-layer.w/forward;
    if (depth<0.0 || depth>1.0) return 1.0;
    int face;
    vec2 st;
    if (a.x>=a.y && a.x>=a.z) {
        face=d.x>=0.0?0:1;
        st=vec2(-sign(d.x)*d.z,-d.y);
    } else if (a.y>=a.z) {
        face=d.y>=0.0?2:3;
        st=vec2(d.x,sign(d.y)*d.z);
    } else {
        face=d.z>=0.0?4:5;
        st=vec2(sign(d.z)*d.x,-d.y);
    }
    int tile=int(layer.y)+face;
    float slice=float(tile>>2);
    vec2 offset=vec2(tile&1,(tile>>1)&1);
    vec2 uv=.5*(offset+.5+st*((.5-4.0/edge)/forward));
    if (volume) return texture(spotDepth,vec4(uv,slice,depth));
    return localVisibility(uv,slice,depth);
}
#endif

// All light shapes share a projection. In particular the filter stays on the
// receiver when the normal offset for self-shadowing is adjusted.
vec3 projected(vec4 layer,vec3 point,vec3 normal,float nl,bool receives,bool volume,vec3 dx,vec3 dy) {
    if (layer.x<0.0) return vec3(1);
    mat4 vp=spotMatrix[int(layer.x)];
    vec4 q=vp*vec4(point,1.0);
    if (q.w<=0.0) return vec3(0);
    vec3 p=q.xyz/q.w*.5+.5;
    vec3 transmission=vec3(1);
    if (layer.z>=0.0) {
        vec3 uvw=vec3(p.x,1.0-p.y,layer.z);
        vec4 filterColor;
        if (volume) filterColor=textureLod(spotCookie,uvw,1.5);
        else {
            // Derivatives come from before the per-tile divergent loop.
            // Differentiate q.xy/q.w explicitly to filter grazing surfaces.
            vec4 x=vp*vec4(dx,0.0),y=vp*vec4(dy,0.0);
            vec2 scale=vec2(.5,-.5)/q.w;
            filterColor=textureGrad(spotCookie,uvw,scale*(x.xy-q.xy*(x.w/q.w)),scale*(y.xy-q.xy*(y.w/q.w)));
        }
        transmission=pow(filterColor.rgb,vec3(2.2))*filterColor.a;
    }
    if (!receives || layer.y<0.0 || p.z<0.0 || p.z>1.0) return transmission;
    if (volume) return transmission*texture(spotDepth,vec4(p.xy,layer.y,p.z));
    // Scale the normal bias by one projected texel in world units. A light
    // tilted toward a surface needs more bias than a light seen head-on.
    float bias=layer.w*q.w*(.35+1.2*sqrt(max(0.0,1.0-nl*nl)));
    q+=vp*vec4(normal*bias,0);
    p=q.xyz/q.w*.5+.5;
    return transmission*localVisibility(p.xy,layer.y,p.z);
}
