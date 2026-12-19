in vec2 clip;
uniform sampler2D source;
uniform sampler2D foreground;
uniform sampler2D background;
uniform float radius;
uniform vec4 grading;
#include "grading.glsl"
out vec4 frag;

vec4 reconstruct(sampler2D layer,vec2 uv,vec2 px) {
    vec4 samples=texture(layer,uv+px)+texture(layer,uv-px);
    samples+=texture(layer,uv+vec2(px.x,-px.y))+texture(layer,uv+vec2(-px.x,px.y));
    return samples*.25;
}
void main() {
    vec4 s=texelFetch(source,ivec2(gl_FragCoord.xy),0);
    float coc=radius*(2.0*s.a-1.0);
    vec2 px=.5/vec2(textureSize(foreground,0));
    vec2 uv=gl_FragCoord.xy*px;
    vec4 f=reconstruct(foreground,uv,px);
    vec4 b=reconstruct(background,uv,px);
    float valid=smoothstep(.01,.12,b.a);
    vec3 behind=mix(s.rgb,b.rgb/max(.001,b.a),valid*smoothstep(.56,2.68,abs(coc)));
    frag=finishColor(behind*(1.0-f.a)+f.rgb);
}
