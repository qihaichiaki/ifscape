uniform sampler2DArrayShadow shadowMap;
uniform mat4 shadowMatrices[3];
uniform int cascadeCount;
uniform sampler2D lightGrid;
uniform vec2 gridScale;
uniform int localLights;
uniform vec3 eye;
uniform vec3 toSun;
uniform vec3 sunlight;
uniform vec3 atmosphere;
uniform vec3 ground;
uniform vec3 fogColor;
uniform vec2 fogRange;
uniform float haze;
const float PI=3.14159265359;

float visibility(vec3 point,float nl) {
    if (nl<=0.0) return 1.0;
    vec2 texel=1.0/vec2(textureSize(shadowMap,0).xy);
    float weight=1.0;
    float value=0.0;
    for (int layer=0;layer<3;++layer) {
        if (layer>=cascadeCount || weight<.0001) break;
        vec3 p=(shadowMatrices[layer]*vec4(point,1.0)).xyz*.5+.5;
        float edge=max(abs(p.x-.5),abs(p.y-.5));
        if (p.z<=0.0 || p.z>=1.0 || edge>=.499) continue;
        float bias=max(.00005,.00037*(1.0-nl));
        float vis=0.0;
        for (int y=-1;y<=1;++y) for (int x=-1;x<=1;++x) {
            vec2 q=p.xy+texel*vec2(x,y);
            vis+=texture(shadowMap,vec4(q,float(layer),p.z-bias));
        }
        float t=weight*(1.0-smoothstep(.415,.498,edge));
        value+=vis*(t/9.0);
        weight-=t;
    }
    return value+weight;
}
vec3 fresnel(vec3 f0,float cosine) {
    float f=clamp(1.0-cosine,0.0,1.0);
    return mix(f0,vec3(1),f*f*f*f*f);
}
vec3 lighting(vec3 n,vec3 v,vec3 l,vec3 diffuse,vec3 f0,float rough) {
    float nl=clamp(dot(n,l),0.0,1.0);
    if (nl<=0.0) return vec3(0);
    vec3 h=normalize(v+l);
    float nv=max(dot(n,v),.0001);
    float nh=clamp(dot(n,h),0.0,1.0);
    vec3 f=fresnel(f0,dot(v,h));
    float a=rough*rough;
    float a2=a*a;
    float denom=nh*nh*(a2-1.0)+1.0;
    float distribution=a2/max(PI*denom*denom,1.e-9);
    float lv=nl*sqrt(nv*nv*(1.0-a2)+a2);
    float ll=nv*sqrt(nl*nl*(1.0-a2)+a2);
    float smith=.5/max(.0001,lv+ll);
    return ((1.0-f)*diffuse/PI+f*(distribution*smith))*nl;
}
vec4 recordAt(int row,int i) {
    return texelFetch(lightGrid,ivec2((row%16)*4+i,row/16),0);
}
vec3 nearby(vec3 point,vec3 n,vec3 v,vec3 diffuse,vec3 f0,float rough) {
    vec3 light=vec3(0);
    if (localLights==0) return light;
    ivec2 tile=clamp(ivec2(gl_FragCoord.xy*gridScale),ivec2(0),ivec2(31,17));
    int slice=min(47,int(log2(1.0+1.0/gl_FragCoord.w)*4.0));
    int row=tile.x+32*(tile.y+18*slice);
    for (int i=0;i<4;++i) {
        ivec4 records=ivec4(recordAt(row,i));
        for (int j=0;j<4;++j) {
            int id=records[j];
            if (id<0) return light;
            vec4 pr=recordAt(id,0);
            vec3 delta=pr.xyz-point;
            float dd=dot(delta,delta);
            float u=dd/(pr.w*pr.w);
            if (u>=1.0 || dot(delta,n)<=0.0) continue;
            vec3 l=delta*inversesqrt(max(dd,.00001));
            vec4 energy=recordAt(id,1);
            float falloff=(1.0-u*u);
            float strength=falloff*falloff/(.04+dd);
            if (energy.w> -1.0) {
                vec4 axis=recordAt(id,2);
                strength*=smoothstep(energy.w,max(energy.w+.00001,axis.w),dot(-l,axis.xyz));
            }
            light+=lighting(n,v,l,diffuse,f0,rough)*energy.rgb*strength;
        }
    }
    return light;
}
vec3 aerial(vec3 point,vec3 v,vec3 c) {
    float distanceToEye=length(eye-point);
    float d=clamp((distanceToEye-fogRange.x)/(fogRange.y-fogRange.x),0.0,1.0);
    float t=smoothstep(0.0,1.0,d);
    float warmth=pow(max(0.0,dot(-v,toSun)),6.0);
    vec3 mist=mix(atmosphere*.52,fogColor,.06+.37*warmth);
    float air=1.0-exp(-d*haze);
    vec3 color=mix(c,mist+.024*warmth*sunlight,air);
    return mix(color,mix(mist,fogColor,t),t);
}
