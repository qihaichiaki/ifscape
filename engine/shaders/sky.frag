in vec2 clip;
uniform mat4 inverseView;
#include "horizon.glsl"
#include "mist.glsl"
#include "panorama.glsl"
uniform vec3 eye;
uniform float haze;
uniform vec3 horizon;
uniform vec3 ground;
uniform vec3 toSun;
uniform vec3 sun;
uniform float sunSize;
uniform float stars;
uniform bool cloudy;
uniform sampler2D cloudMap;
uniform sampler3D noiseVolume;
uniform vec4 night; // moon mix, nebula strength, polar light strength, world time
out vec4 frag;

float dust(vec3 p) {
    vec3 cell=floor(p);
    vec3 u=fract(cell*vec3(.1031,.1030,.0973));
    u+=dot(u,u.yxz+31.13);
    float n=fract((u.x+u.y)*u.z);
    float d=length(fract(p)-.5);
    return smoothstep(.978,1.0,n)*(1.0-smoothstep(.05,.33,d));
}

// Direction space keeps the field stationary as the camera travels or reflects.
vec3 stellarDust(vec3 d) {
    vec4 plume=textureLod(noiseVolume,d*1.58,0.0);
    vec3 q=d*4.1+.23*plume.rgb;
    vec4 lane=textureLod(noiseVolume,q,0.0);
    vec4 fine=textureLod(noiseVolume,3.7*q,0.0);
    float h=dot(d,vec3(-.32,1.0,.18))-.16+(plume.r-.5)*.34+(lane.r-.5)*.086;
    float belt=exp(-h*h*42.0);
    float cloud=.75*plume.r+.55*lane.r+.33*lane.b+.23*fine.r+.14*fine.g;
    float knots=smoothstep(.71,1.3,cloud);
    float split=exp(-h*h*392.0)*smoothstep(.1,.7,lane.g+.3*fine.g);
    vec3 tint=mix(vec3(.031,.14,.38),vec3(.34,.082,.32),smoothstep(-.09,.09,h+lane.g*.12));
    float sparkle=.22*dust(604.0*d)+.35*dust(317.0*d+.37);
    return (tint*knots+vec3(.75,.81,1.0)*(sparkle+.045*knots*knots))*belt*(1.0-.83*split);
}

vec3 polarLights(vec3 d) {
    float t=night.w*.064;
    vec2 arc=d.xz/max(length(d.xz),.001);
    vec3 u=vec3(arc*1.32,t*.07);
    vec4 wave=textureLod(noiseVolume,u,0.0);
    u.xy+=.21*wave.rg;
    float h=d.y-.15-(wave.r-.4)*.30-.05*wave.b;
    vec4 wisps=textureLod(noiseVolume,vec3(u.xy*5.3,h*.9+t*.12),0.0);
    h+=.026*(wisps.r-.5);
    float flicker=textureLod(noiseVolume,vec3(u.xy*12.0,h+t*.21),0.0).a;
    float rays=.47*wisps.g+.4*wisps.r+.13*flicker;
    float veil=smoothstep(.3,.86,rays)*smoothstep(-.018,.032,h)*exp(-max(h,0.0)*9.0);
    vec3 tint=mix(vec3(.011,.95,.61),vec3(.34,.08,.87),smoothstep(.025,.195,h));
    return tint*veil*smoothstep(.22,.64,wave.g);
}

vec3 lunarDisc(vec3 delta) {
    float n=sqrt(max(0.0,1.0-dot(delta,delta)));
    vec3 p=delta-toSun*n;
    vec4 sea=textureLod(noiseVolume,p*.51,0.0);
    vec4 spots=textureLod(noiseVolume,p*1.87+sea.rgb*.032,0.0);
    vec4 grain=textureLod(noiseVolume,p*6.7,0.0);
    float land=.71*sea.r+.39*sea.g+.16*spots.b+.1*grain.b;
    float albedo=.73+.72*smoothstep(.51,.67,land)+.38*grain.r+.24*spots.b;
    return (vec3(.16,.29,.52)+sun*.48)*albedo*(.69+.31*n);
}

void main() {
    vec4 a=inverseView*vec4(clip,-1,1);
    vec4 b=inverseView*vec4(clip,1,1);
    vec3 ray=normalize(b.xyz/b.w-a.xyz/a.w);
    float altitude=max(ray.y,0.0);
    vec3 color=airLight(ray,toSun,sun,horizon,haze);
    color=mix(color,ground,smoothstep(0.0,.95,-ray.y)*.84);
    if (stars>0.0) color+=stars*(dust(ray*199.0)+.53*dust(ray*378.0))*smoothstep(.045,.3,altitude);
    if (night.y>0.0) color+=night.y*stellarDust(ray)*smoothstep(.015,.21,ray.y);
    if (night.z>0.0) color+=night.z*polarLights(ray)*smoothstep(.015,.14,ray.y);
    vec3 delta=(ray-toSun)/(sunSize*.02);
    float disc=length(delta);
    vec3 body=color+sun*2.0;
    if (night.x>0.0 && disc<1.04) body=mix(body,lunarDisc(delta),night.x);
    color=mix(body,color,smoothstep(.964,1.038,disc));
    if (distant.w>0.0)
        color=mix(color,textureLod(panorama,skyDirection(ray),0.0).rgb*distant.z,distant.w);
    if (cloudy) {
        vec2 uv=clip*.5+.5;
        vec2 offset=.75/vec2(textureSize(cloudMap,0));
        vec4 layer=texture(cloudMap,uv)*.30;
        layer+=.175*(texture(cloudMap,uv+offset)+texture(cloudMap,uv-offset)+
                     texture(cloudMap,uv+vec2(offset.x,-offset.y))+texture(cloudMap,uv+vec2(-offset.x,offset.y)));
        color=color*(1.0-layer.a)+layer.rgb;
    }
    if (mistProfile.x>0.0) {
        vec3 origin=mistStart(eye,eye+a.xyz/a.w);
        color=heightFog(origin,ray,mistProfile.w,color,toSun,sun);
    }
    frag=vec4(color,1.0);
}
