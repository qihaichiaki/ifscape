in vec2 uv;
in vec4 tint;
in vec2 coord;
flat in vec2 size;
flat in float style;
uniform sampler2D image;
out vec4 frag;
void main() {
    vec4 texel=texture(image,uv);
    frag=texel*tint;
    if (style>0.0) {
        vec2 q=abs(coord-0.5)*size-size*0.5+style;
        float d=length(max(q,vec2(0.0)))+min(max(q.x,q.y),0.0)-style;
        frag.a*=1.0-smoothstep(-0.8,0.8,d);
    } else if (style < -4.5) {
        vec2 p=abs((coord-.5)*size);
        float d;
        if (style < -5.5) {
            d=length(vec2(max(0.0,p.x-uv.y),p.y))-uv.x;
        } else {
            // Fold around the sweep bisector. Outside the sector the
            // closest point is the round end cap, even on a major arc.
            p.x=(coord.x-.5)*size.x;
            vec2 tip=vec2(cos(uv.y),sin(uv.y));
            float r=size.x*.5-uv.x-1.5;
            d=(p.x*tip.y>=p.y*tip.x ? abs(length(p)-r) : length(p-tip*r))-uv.x;
        }
        float edge=max(.18,.6*fwidth(d));
        frag.a*=1.0-smoothstep(-edge,edge,d);
    } else if (style <= -3.0) {
        frag.rgb=mix(frag.rgb,vec3(1.0),-style-3.0);
    } else if (style < -1.5) {
        frag.a*=1.0-smoothstep(0.02,0.5,length(coord-0.5));
    } else if (style < -0.5) {
        frag=vec4(tint.rgb,tint.a*texel.r);
    }
}
