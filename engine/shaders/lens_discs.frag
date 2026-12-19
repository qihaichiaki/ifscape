uniform sampler2D foreground;
uniform sampler2D background;
uniform sampler2D tiles;
uniform int span;
uniform float radius;
layout(location=0) out vec4 nearColor;
layout(location=1) out vec4 farColor;

const mat2 turn=mat2(-.737368879,.675490294,-.675490294,-.737368879);

// An emitter contributes even if the receiving pixel is in focus.
// Tiles bound the search without limiting the extent of a near silhouette.
float support(ivec2 coord) {
    ivec2 center=coord/span;
    ivec2 size=textureSize(tiles,0);
    float widest=0.0;
    for (int j=-1;j<=1;++j) for (int i=-1;i<=1;++i) {
        ivec2 q=clamp(center+ivec2(i,j),ivec2(0),size-1);
        widest=max(widest,texelFetch(tiles,q,0).r);
    }
    return widest*radius;
}

vec4 nearField(vec2 uv,vec2 px,vec2 ray,float reach) {
    if (reach<.225) return vec4(0);
    // Integrate disc area in radial shells. A linear step in distance
    // retains a dense centre for small discs near much larger ones.
    const int taps=64;
    float stepSize=(reach+.63)/float(taps);
    vec4 sum=vec4(0);
    for (int i=0;i<taps;++i) {
        float d=(float(i)+.5)*stepSize;
        vec4 s=texture(foreground,uv+px*ray*d);
        float r=s.a*radius;
        float coverage=clamp(r+.5-d,0.0,1.0);
        float area=2.0*d*stepSize;
        float weight=coverage*area/max(.5,r*r+.082);
        sum+=s*(weight/max(.001,s.a));
        ray=turn*ray;
    }
    // Return premultiplied colour for the full resolution reconstruction.
    return sum/max(1.0,sum.a);
}
vec4 farField(vec2 uv,vec2 px,vec2 ray,float reach) {
    vec4 center=texture(background,uv);
    bool hole=center.a<.04;
    float r0=radius*max(0.0,(center.a-.1)/.9);
    float r=hole?reach+.51:r0;
    if (r<.45) return center/max(center.a,.001);
    // Distant radiance cannot leak into an in-focus subject. Reject
    // taps whose own circle stops short of the reconstruction point.
    vec4 sum=center/max(center.a,.001);
    const int taps=56;
    for (int i=0;i<taps;++i) {
        float d=r*sqrt((float(i)+.5)/float(taps));
        vec4 s=texture(background,uv+px*ray*d);
        float extent=radius*max(0.0,(s.a-.1)/.9);
        float weight=hole?1.0:clamp(extent+.69-d,0.0,1.0);
        sum+=s*(weight/max(.001,s.a));
        ray=turn*ray;
    }
    return sum/max(.001,sum.a);
}
void main() {
    vec2 px=1.0/vec2(textureSize(foreground,0));
    vec2 uv=gl_FragCoord.xy*px;
    float reach=support(ivec2(gl_FragCoord.xy));
    // Four interleaved, static orientations. No dependence on frame time.
    float sector=mod(gl_FragCoord.x,2.0)+2.0*mod(gl_FragCoord.y,2.0);
    vec2 ray=vec2(cos(1.571*sector),sin(1.571*sector));
    nearColor=nearField(uv,px,ray,reach);
    farColor=farField(uv,px,ray,reach);
}
