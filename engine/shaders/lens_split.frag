uniform sampler2D source;
uniform float radius;
layout(location=0) out vec4 nearColor;
layout(location=1) out vec4 farColor;

void main() {
    // Keep both sides of an edge in mixed 2x2 footprints. Premultiplying
    // by radius prevents a bilinear tap at an edge from picking up black.
    ivec2 base=ivec2(gl_FragCoord.xy)*2;
    ivec2 size=textureSize(source,0);
    vec4 front=vec4(0),back=vec4(0);
    float available=0.0;
    for (int j=0;j<=1;++j) for (int i=0;i<=1;++i) {
        vec4 s=texelFetch(source,min(base+ivec2(i,j),size-1),0);
        float coc=2.0*s.a-1.0;
        float close=smoothstep(.4,1.8,-coc*radius);
        front+=vec4(s.rgb,1.0)*(max(0.0,-coc)*close);
        // A zero aperture sample is still a valid background behind an
        // unfocused foreground. Reserve alpha zero for a missing sample.
        float weight=(1.0-close)*(.1+.9*max(0.0,coc));
        back+=vec4(s.rgb,1.0)*weight;
        available+=1.0-close;
    }
    nearColor=front*.25;
    farColor=back/max(.001,available);
}
