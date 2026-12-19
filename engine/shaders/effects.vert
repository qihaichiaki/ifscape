layout(location=0) in vec3 position;
layout(location=1) in vec2 uv;
layout(location=2) in vec4 color;
layout(location=3) in float style;
uniform mat4 viewProjection;
uniform vec3 eye;
uniform vec2 fog;
#include "mist.glsl"
out vec2 coord;
out vec4 tint;
flat out float mode;
void main() {
    mode=style;
    coord=uv;
    tint=color;
    tint.a*=1.0-smoothstep(fog.x,fog.y,distance(position,eye));
    if (mistProfile.x>0.0) {
        vec3 origin=mistStart(eye,position);
        vec3 ray=position-origin;
        float span=length(ray);
        tint.a*=mistVisibility(origin,ray/max(span,.000001),span);
    }
    gl_Position=viewProjection*vec4(position,1);
}
