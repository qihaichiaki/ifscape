layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec2 texcoord;
layout(location=3) in vec4 color;
layout(location=4) in vec4 joints;
layout(location=5) in vec4 weights;
layout(std140) uniform Bones { mat4 palette[64]; };
uniform bool skinned;
uniform mat4 model;
uniform mat4 viewProjection;
uniform mat4 lightProjection;
out vec2 uv;
out vec4 vertex;
out vec3 world;
out vec3 normalWS;
out vec4 lightClip;
void main() {
    mat4 transform=model;
    if (skinned) {
        ivec4 j=ivec4(joints);
        mat4 skin=palette[j.x]*weights.x+palette[j.y]*weights.y
                 +palette[j.z]*weights.z+palette[j.w]*weights.w;
        transform=transform*skin;
    }
    vec4 w=transform*vec4(position,1.0);
    world=w.xyz;
    normalWS=normalize(transpose(inverse(mat3(transform)))*normal);
    uv=texcoord;
    vertex=color;
    lightClip=lightProjection*w;
    gl_Position=viewProjection*w;
}
