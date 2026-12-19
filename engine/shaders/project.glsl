uniform highp sampler2DArrayShadow spotDepth;
uniform highp sampler2DArray spotCookie;
uniform mat4 spotMatrix[8];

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
    vec2 r=vec2(.68)/vec2(textureSize(spotDepth,0).xy);
    float visibility=0.0;
    visibility+=texture(spotDepth,vec4(p.xy+r,layer.y,p.z));
    visibility+=texture(spotDepth,vec4(p.xy+vec2(r.x,-r.y),layer.y,p.z));
    visibility+=texture(spotDepth,vec4(p.xy+vec2(-r.x,r.y),layer.y,p.z));
    visibility+=texture(spotDepth,vec4(p.xy-r,layer.y,p.z));
    return transmission*(visibility*.25);
}
