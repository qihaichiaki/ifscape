in vec2 clip;
uniform sampler2D source;
out vec4 frag;
void main() {
    vec2 uv=clip*.5+.5;
    vec2 px=.75/vec2(textureSize(source,0));
    vec3 c=vec3(0);
    for (int j=-1;j<=1;++j) for (int i=-1;i<=1;++i) {
        float weight=float((2-abs(i))*(2-abs(j)));
        c+=texture(source,uv+vec2(i,j)*px).rgb*weight;
    }
    frag=vec4(c*(.82/16.0),0.0);
}
