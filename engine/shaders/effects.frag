in vec2 coord;
in vec4 tint;
flat in float mode;
uniform sampler2D image;
out vec4 frag;
void main() {
    vec2 p=coord*2.0-1.0;
    float radius=mode>1.5?abs(p.x):length(p);
    float edge=max(.0,1.0-radius);
    float profile=edge*edge*(.5+2.5*edge*edge);
    if(mode>2.5) {
        float rim=1.0-smoothstep(.0,.035,abs(coord.x-.965));
        profile=smoothstep(.0,.25,coord.x)*(1.0-smoothstep(.97,1.0,coord.x))*(.4+1.4*rim);
    }
    vec4 texel=texture(image,coord);
    frag=mode<.5?tint*vec4(pow(texel.rgb,vec3(2.2)),texel.a):vec4(tint.rgb,profile*tint.a);
}
