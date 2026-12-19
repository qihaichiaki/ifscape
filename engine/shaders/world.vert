layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec2 texcoord;
layout(location=3) in vec4 color;
layout(location=4) in vec4 joints;
layout(location=5) in vec4 weights;
layout(location=6) in vec4 tangent;
layout(location=7) in mat4 instanceTransform;
layout(location=11) in vec4 instanceColor;
layout(std140) uniform Bones { mat4 palette[64]; };
uniform bool skinned;
uniform bool instanced;
uniform mat4 model;
uniform vec4 tint;
uniform mat4 viewProjection;
out vec2 uv;
out vec4 vertex;
out vec3 world;
out vec3 normalWS;
out vec4 tangentWS;
flat out vec3 objectColor;
void main() {
    mat4 transform=instanced?instanceTransform:model;
    if (skinned) {
        ivec4 j=ivec4(joints);
        mat4 skin=palette[j.x]*weights.x+palette[j.y]*weights.y
                 +palette[j.z]*weights.z+palette[j.w]*weights.w;
        transform=transform*skin;
    }
    vec4 w=transform*vec4(position,1.0);
    world=w.xyz;
    mat3 basis=mat3(transform);
    normalWS=normalize(transpose(inverse(basis))*normal);
    tangentWS=vec4(basis*tangent.xyz,tangent.w*sign(determinant(basis)));
    uv=texcoord;
    vec4 instanceTint=instanced?instanceColor:tint;
    vertex=color*instanceTint;
    objectColor=instanceTint.rgb;
    gl_Position=viewProjection*w;
}
