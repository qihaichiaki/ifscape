in vec2 clip;
uniform mat4 inverseView;
uniform vec3 sky;
uniform vec3 horizon;
uniform vec3 ground;
uniform vec3 toSun;
uniform vec3 sun;
out vec4 frag;
void main() {
    vec4 a=inverseView*vec4(clip,-1,1);
    vec4 b=inverseView*vec4(clip,1,1);
    vec3 ray=normalize(b.xyz/b.w-a.xyz/a.w);
    float altitude=max(ray.y,0.0);
    vec3 color=mix(horizon,sky,1.0-exp(-altitude*3.35));
    color=mix(color,ground,smoothstep(0.0,.95,-ray.y)*.84);
    float toward=max(dot(toSun,ray),0.0);
    color+=sun*(.13*pow(toward,10.0)+.25*pow(toward,130.0));
    color=mix(color,sun*1.12,smoothstep(.9989,.9991,toward));
    frag=vec4(color,1.0);
}
