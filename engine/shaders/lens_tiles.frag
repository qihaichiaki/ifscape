uniform sampler2D source;
uniform int span;
out vec4 frag;

void main() {
    ivec2 at=ivec2(gl_FragCoord.xy)*span;
    ivec2 stop=min(at+ivec2(span),textureSize(source,0));
    float widest=0.0;
    for (int y=at.y;y<stop.y;++y) for (int x=at.x;x<stop.x;++x)
        widest=max(widest,texelFetch(source,ivec2(x,y),0).a);
    frag=vec4(widest,0,0,1);
}
