in vec2 clip;
uniform mat4 inverseView;
uniform vec3 sky;
uniform vec3 horizon;
uniform vec3 ground;
uniform vec3 toSun;
uniform vec3 sun;
uniform float sunSize;
uniform float stars;
uniform bool cloudy;
uniform sampler2D cloudMap;
out vec4 frag;

float dust(vec3 p) {
    vec3 cell=floor(p);
    vec3 u=fract(cell*vec3(.1031,.1030,.0973));
    u+=dot(u,u.yxz+31.13);
    float n=fract((u.x+u.y)*u.z);
    float d=length(fract(p)-.5);
    return smoothstep(.978,1.0,n)*(1.0-smoothstep(.05,.33,d));
}
void main() {
    vec4 a=inverseView*vec4(clip,-1,1);
    vec4 b=inverseView*vec4(clip,1,1);
    vec3 ray=normalize(b.xyz/b.w-a.xyz/a.w);
    float altitude=max(ray.y,0.0);
    float toward=clamp(dot(toSun,ray),0.0,1.0);
    vec3 high=mix(sky,sky*vec3(.51,.63,.77),smoothstep(.23,.95,altitude));
    vec3 color=mix(horizon,high,1.0-exp(-altitude*10.4));
    color=mix(color,ground,smoothstep(0.0,.95,-ray.y)*.84);
    if (stars>0.0) color+=stars*(dust(ray*199.0)+.53*dust(ray*378.0))*smoothstep(.045,.3,altitude);
    float disc=length(toSun-ray)/sunSize;
    color+=sun*(.052*pow(toward,9.0)+.10*pow(toward,80.0)+.38*pow(toward,640.0));
    color+=sun*(1.0-smoothstep(.0185,.0205,disc))*2.0;
    if (cloudy) {
        vec2 uv=clip*.5+.5;
        vec2 offset=.75/vec2(textureSize(cloudMap,0));
        vec4 layer=texture(cloudMap,uv)*.30;
        layer+=.175*(texture(cloudMap,uv+offset)+texture(cloudMap,uv-offset)+
                     texture(cloudMap,uv+vec2(offset.x,-offset.y))+texture(cloudMap,uv+vec2(-offset.x,offset.y)));
        color=color*(1.0-layer.a)+layer.rgb;
    }
    frag=vec4(color,1.0);
}
