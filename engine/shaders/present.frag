in vec2 clip;
uniform sampler2D source;
uniform sampler2D depthMap;
uniform bool fxaa;
uniform float sharpness;
out vec4 frag;
float luma(vec3 c) { return dot(c,vec3(.299,.587,.114)); }
vec3 filterEdges(vec2 uv,vec3 c) {
    vec2 px=1.0/vec2(textureSize(source,0));
    float m=luma(c);
    float a=luma(texture(source,uv-px).rgb);
    float b=luma(texture(source,uv+vec2(px.x,-px.y)).rgb);
    float d=luma(texture(source,uv+vec2(-px.x,px.y)).rgb);
    float e=luma(texture(source,uv+px).rgb);
    float lo=min(m,min(min(a,b),min(d,e)));
    float hi=max(m,max(max(a,b),max(d,e)));
    if (hi-lo<max(.04,.112*hi)) return c;
    vec2 line=vec2((a+b)-(d+e),(b+e)-(a+d));
    float damp=max(.008,(a+b+d+e)*.03125);
    vec2 stepUV=px*clamp(line/(min(abs(line.x),abs(line.y))+damp),vec2(-7),vec2(7));
    vec3 inner=.5*(texture(source,uv-stepUV/6.0).rgb+texture(source,uv+stepUV/6.0).rgb);
    vec3 outer=.5*inner+.25*(texture(source,uv-stepUV*.5).rgb+texture(source,uv+stepUV*.5).rgb);
    float l=luma(outer);
    return l<lo || l>hi ? inner:outer;
}
void main() {
    vec2 uv=clip*.5+.5;
    vec3 c=texture(source,uv).rgb;
    // Sharpen in display space to keep the unsharp mask out of temporal feedback.
    if (sharpness>0.0) {
        vec3 a=textureOffset(source,uv,ivec2(-1,0)).rgb;
        vec3 b=textureOffset(source,uv,ivec2(1,0)).rgb;
        vec3 d=textureOffset(source,uv,ivec2(0,1)).rgb;
        vec3 e=textureOffset(source,uv,ivec2(0,-1)).rgb;
        vec3 delta=clamp(c-.25*(a+b+d+e),vec3(-.12),vec3(.12));
        c=clamp(c+sharpness*delta,vec3(0),vec3(1));
    }
    frag=vec4(fxaa?filterEdges(uv,c):c,1.0);
    gl_FragDepth=texture(depthMap,uv).x;
}
