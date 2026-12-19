in vec2 uv;
in vec4 vertex;
in vec3 world;
uniform sampler2D albedoMap;
uniform sampler2D depthMap;
uniform float alphaCutoff;
uniform float nearFade;
uniform vec3 eye;
uniform vec4 factor;
uniform vec2 lens;
out vec4 frag;
#include "lod.glsl"
void main() {
    if (gl_FragCoord.z>=texelFetch(depthMap,ivec2(gl_FragCoord.xy),0).r) discard;
    if (!lodVisible() || !nearVisible(eye,world,nearFade)) discard;
    if (texture(albedoMap,uv).a*factor.a*vertex.a<alphaCutoff) discard;
    float coc=lens.x*(lens.y-gl_FragCoord.w);
    frag=vec4(0,0,0,.5+.5*clamp(coc,-1.0,1.0));
}
