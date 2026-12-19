in vec2 clip;
out vec4 frag;
uniform mat4 inverseView;
uniform vec3 eyePosition;
uniform vec3 toSun;
uniform vec3 lightColor;
uniform vec3 skyColor;
uniform vec3 ambient;
uniform vec3 horizon;
uniform int steps;
#include "atmosphere.glsl"

float density(vec3 p,bool detail) {
    float h=(p.y-460.0)/920.0;
    if (h<0.0 || h>1.0) return 0.0;
    float wet=humidity(p.xz);
    // A low, flat condensation level and a variable top give towers and
    // broad bases rather than a uniformly filled slab.
    float cap=clamp(.56+2.35*(wet-.43),.15,1.0);
    float shape=smoothstep(.0,.15,h)*(1.0-smoothstep(.24*cap,cap,h));
    vec3 q=(p+vec3(h*125.0,0,0))*vec3(.00041,.00022,.00041);
    vec4 cells=textureLod(noiseVolume,q,0.0);
    float body=.67*wet+.33*cells.r+(weather.x-.55)*.63;
    float billow=dot(cells.gba,vec3(.53,.31,.16));
    float core=body+(billow-.53)*.35-(1.0-shape)*.32-.419;
    if (core<=0.0) return 0.0;
    if (detail) {
        vec4 erosion=textureLod(noiseVolume,q*4.87+vec3(0,.24,weather.z*.005),0.0);
        float cut=1.0-dot(erosion.gba,vec3(.54,.29,.17));
        core-=cut*.127;
        core+=(textureLod(noiseVolume,q*13.3,0.0).g-.53)*.045;
    }
    return clamp(core*7.4,0.0,1.0);
}
void main() {
    vec4 farPoint=inverseView*vec4(clip,1,1);
    vec4 nearPoint=inverseView*vec4(clip,-1,1);
    vec3 ray=normalize(farPoint.xyz/farPoint.w-nearPoint.xyz/nearPoint.w);
    vec3 origin=airMass(eyePosition);
    vec2 bounds=(vec2(460,1380)-origin.y)/(abs(ray.y)<.00001?.00001:ray.y);
    float enter=max(0.0,min(bounds.x,bounds.y));
    float leave=min(13800.0,max(bounds.x,bounds.y));
    if (enter>=leave) { frag=vec4(0); return; }
    float ds=(leave-enter)/float(steps);
    float trans=1.0;
    float cosine=max(dot(ray,toSun),0.0);
    float silver=pow(cosine,28.0)*.40+pow(cosine,180.0)*1.05;
    vec3 color=vec3(0);
    float jitter=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))));
    float start=enter+jitter*ds;
    for (int i=0;i<80;++i) {
        if (i>=steps || trans<.009) break;
        float dist=start+float(i)*ds;
        vec3 p=origin+dist*ray;
        float d=density(p,true);
        if (d<=.002) continue;
        float h=smoothstep(460.0,1260.0,p.y);
        float depth=.7*density(p+toSun*41.0,false)+1.3*density(p+toSun*103.0,false)+
                    1.5*density(p+toSun*229.0,false)+2.0*density(p+toSun*443.0,false);
        float through=exp(-depth*1.36);
        vec3 indirect=mix(ambient*.30+horizon*.11+skyColor*.175,ambient*.8+skyColor*.28,h);
        vec3 lit=lightColor*((.29+silver)*through+.09*exp(-depth*.38));
        lit*=1.0+.38*pow(1.0-d,2.0);
        vec3 scattering=indirect+lit;
        float alpha=1.0-exp(-d*ds*.017);
        color+=trans*alpha*scattering;
        trans*=1.0-alpha;
    }
    float horizonFade=1.0-smoothstep(4900.0,13400.0,enter);
    frag=vec4(color,1.0-trans)*horizonFade;
}
