in vec2 uv;
in vec4 vertex;
uniform sampler2D albedoMap;
uniform float alphaCutoff;
uniform vec4 factor;
#include "lod.glsl"
void main() {
    if (!lodVisible()) discard;
    if (alphaCutoff>0.0 && texture(albedoMap,uv).a*factor.a*vertex.a<alphaCutoff) discard;
}
