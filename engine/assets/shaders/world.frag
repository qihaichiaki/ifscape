in vec2 uv;
in vec4 vertex;
in vec3 world;
in vec3 normalWS;
in vec4 lightClip;
uniform sampler2D albedoMap;
uniform sampler2D metalRoughMap;
uniform sampler2D emissiveMap;
uniform sampler2DShadow shadowMap;
uniform vec3 eye;
uniform vec3 toSun;
uniform vec3 sunlight;
uniform vec3 atmosphere;
uniform vec3 ground;
uniform vec3 fogColor;
uniform vec2 fogRange;
uniform vec4 factor;
uniform vec2 material;
uniform vec3 emissive;
uniform float alphaCutoff;
uniform bool receiveShadow;
uniform bool unlit;
uniform bool blendMode;
out vec4 frag;
const float PI=3.14159265359;
vec3 linearColor(vec3 c) { return pow(max(c,vec3(0.0)),vec3(2.2)); }
vec3 displayColor(vec3 c) { return pow(max(c,vec3(0.0)),vec3(1.0/2.2)); }

float visibility(float nl) {
    if (!receiveShadow || nl<=0.0) return 1.0;
    vec3 p=lightClip.xyz/lightClip.w*.5+.5;
    if (p.z<=0.0 || p.z>=1.0) return 1.0;
    float edge=max(abs(p.x-.5),abs(p.y-.5));
    if (edge>=.5) return 1.0;
    vec2 texel=1.0/vec2(textureSize(shadowMap,0));
    float bias=max(.00014,.00105*(1.0-nl));
    float vis=0.0;
    for (int x=-1;x<=1;++x) for (int y=-1;y<=1;++y) {
        vis+=texture(shadowMap,vec3(p.xy+vec2(float(x),float(y))*texel,p.z-bias));
    }
    return mix(vis/9.0,1.0,smoothstep(.445,.5,edge));
}
float geometry(float cosine,float k) { return cosine/(cosine*(1.0-k)+k); }
vec3 brdf(vec3 n,vec3 v,vec3 base,float metal,float rough) {
    vec3 h=normalize(v+toSun);
    float nl=max(dot(n,toSun),0.0);
    float nv=max(dot(n,v),.0001);
    float nh=max(dot(n,h),0.0);
    float vh=max(dot(v,h),0.0);
    float a=rough*rough;
    float a2=a*a;
    float denom=nh*nh*(a2-1.0)+1.0;
    float d=a2/max(PI*denom*denom,.00001);
    float k=(rough+1.0)*(rough+1.0)*.125;
    float g=geometry(nl,k)*geometry(nv,k);
    vec3 f0=mix(vec3(.04),base,metal);
    vec3 f=f0+(1.0-f0)*pow(max(1.0-vh,0.0),5.0);
    vec3 specular=d*g*f/max(4.0*nl*nv,.0001);
    vec3 diffuse=(1.0-f)*(1.0-metal)*base/PI;
    float visible=visibility(nl);
    vec3 direct=(diffuse+specular)*sunlight*nl*visible;
    float hemi=.5+.5*n.y;
    vec3 ambient=mix(ground*.23,atmosphere*.78,hemi);
    vec3 indirect=ambient*base*(1.0-.72*metal);
    vec3 env=mix(ground*.45,atmosphere,.5+.5*reflect(-v,n).y);
    indirect+=env*f0*(.44-.26*rough);
    return direct+indirect;
}
void main() {
    vec4 texel=texture(albedoMap,uv);
    float alpha=texel.a*factor.a*vertex.a;
    if (alpha<alphaCutoff) discard;
    vec3 base=linearColor(texel.rgb)*factor.rgb*vertex.rgb;
    vec3 n=normalize(normalWS);
    if (!gl_FrontFacing) n=-n;
    vec3 v=normalize(eye-world);
    vec3 mr=texture(metalRoughMap,uv).rgb;
    float metal=clamp(material.x*mr.b,0.0,1.0);
    float rough=clamp(material.y*mr.g,.07,1.0);
    vec3 color=unlit?base:brdf(n,v,base,metal,rough);
    color+=emissive*linearColor(texture(emissiveMap,uv).rgb);
    if (!unlit) color=color/(1.0+.13*max(color-.55,vec3(0.0)));
    float fog=smoothstep(fogRange.x,fogRange.y,length(eye-world));
    vec3 tone=mix(displayColor(color),fogColor,fog);
    frag=vec4(tone,blendMode?alpha:1.0);
}
