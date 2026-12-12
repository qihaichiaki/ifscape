layout(location=0) in vec3 position;
layout(location=1) in vec2 texcoord;
layout(location=2) in vec4 color;
layout(location=3) in vec2 local;
layout(location=4) in vec2 extent;
layout(location=5) in float mode;
uniform vec2 resolution;
out vec2 uv;
out vec4 tint;
out vec2 coord;
flat out vec2 size;
flat out float style;
void main() {
    gl_Position=vec4((position.xy/resolution*2.0-1.0)*vec2(1.0,-1.0),position.z*2.0-1.0,1.0);
    uv=texcoord;
    tint=color;
    coord=local;
    size=extent;
    style=mode;
}
