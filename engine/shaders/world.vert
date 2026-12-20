layout(location=0) in vec3 position;
layout(location=1) in vec3 normal;
layout(location=2) in vec2 texcoord;
layout(location=3) in vec4 color;
layout(location=4) in vec4 joints;
layout(location=5) in vec4 weights;
layout(location=6) in vec4 tangent;
layout(location=7) in mat4 instanceTransform;
layout(location=11) in vec4 instanceColor;
layout(location=12) in float instanceTransition;
layout(std140) uniform Bones { mat4 palette[256]; };
uniform bool skinned;
uniform bool instanced;
uniform float transition;
uniform mat4 model;
uniform vec4 tint;
uniform mat4 viewProjection;
uniform vec4 mapping;
uniform vec3 wind;
uniform float sway;
out vec2 uv;
out vec4 vertex;
out vec3 world;
out vec3 normalWS;
out vec4 tangentWS;
flat out vec3 objectColor;
flat out float lodWeight;
void main() {
    mat4 transform=instanced?instanceTransform:model;
    lodWeight=instanced?instanceTransition:transition;
    if (skinned) {
        ivec4 j=ivec4(joints);
        mat4 skin=palette[j.x]*weights.x+palette[j.y]*weights.y
                 +palette[j.z]*weights.z+palette[j.w]*weights.w;
        transform=transform*skin;
    }
    vec4 w=transform*vec4(position,1.0);
    // World-space forcing stays coherent across instances and through every
    // pass. A negative amplitude pins the top seam of banners and leaf cards.
    if (sway!=0.0) {
        float weight=sway<0.0?clamp(texcoord.y,0.0,1.0):1.0;
        float big=dot(w.xz,vec2(.31,.19))+wind.z*1.62;
        float small=dot(w.xyz,vec3(1.12,1.45,.82))+wind.z*4.42;
        float a=abs(sway)*weight;
        w.xz+=wind.xy*a*(.55*sin(big)+.21*sin(small)+.17*cos(big*1.97));
        w.y+=length(wind.xy)*a*(.19*cos(small)+.11*sin(small*2.18));
    }
    world=w.xyz;
    mat3 basis=mat3(transform);
    normalWS=normalize(transpose(inverse(basis))*normal);
    tangentWS=vec4(basis*tangent.xyz,tangent.w*sign(determinant(basis)));
    uv=texcoord*mapping.xy+mapping.zw;
    vec4 instanceTint=instanced?instanceColor:tint;
    vertex=color*instanceTint;
    objectColor=instanceTint.rgb;
    gl_Position=viewProjection*w;
}
