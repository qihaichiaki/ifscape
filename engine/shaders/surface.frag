in vec2 uv;
in vec4 vertex;
in vec3 world;
in vec3 normalWS;
uniform sampler2D albedoMap;
uniform float alphaCutoff;
uniform float nearFade;
uniform vec4 factor;
uniform vec3 eye;
uniform mat4 toView;
out vec4 frag;
#include "lod.glsl"
void main() {
    if (!lodVisible() || !nearVisible(eye,world,nearFade)) discard;
    if (alphaCutoff>0.0 && texture(albedoMap,uv).a*factor.a*vertex.a<alphaCutoff) discard;
    vec3 n=normalize(mat3(toView)*normalWS);
    if (!gl_FrontFacing) n=-n;
    frag=vec4(n*.5+.5,1);
}
