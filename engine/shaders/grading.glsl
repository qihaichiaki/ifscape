uniform vec4 balance;
uniform bool filmic;
uniform sampler3D lookMap;
uniform vec3 lookLow;
uniform vec3 lookScale;
// Negative applies a scene-linear table. Positive applies a display table.
uniform float lookAmount;
const vec3 lumaWeights=vec3(.2126,.7152,.0722);

vec3 transformLook(vec3 value) {
    vec3 coord=clamp((value-lookLow)*lookScale,0.0,1.0);
    ivec3 last=textureSize(lookMap,0)-ivec3(1);
    vec3 p=coord*vec3(last);
    ivec3 base=min(ivec3(p),last-ivec3(1));
    vec3 f=p-vec3(base);
    // Sort local coordinates and their axes together. Each permutation
    // selects a tetrahedron sharing the neutral diagonal. Fetch the four
    // corners directly to retain precision even with a 2x2x2 volume.
    ivec3 a=ivec3(1,0,0),b=ivec3(0,1,0),d=ivec3(0,0,1),tmp;
    if (f.x<f.y) { f.xy=f.yx; tmp=a; a=b; b=tmp; }
    if (f.y<f.z) { f.yz=f.zy; tmp=b; b=d; d=tmp; }
    if (f.x<f.y) { f.xy=f.yx; tmp=a; a=b; b=tmp; }
    vec3 mapped=texelFetch(lookMap,base,0).rgb*(1.0-f.x)
               +texelFetch(lookMap,base+a,0).rgb*(f.x-f.y)
               +texelFetch(lookMap,base+a+b,0).rgb*(f.y-f.z)
               +texelFetch(lookMap,base+ivec3(1),0).rgb*f.z;
    return mix(value,mapped,abs(lookAmount));
}

// A soft toe and shoulder joined at 18% gray. Mix toward luminance
// before the sigmoid, then undo most of that mix below the shoulder.
// Bright saturated emitters can approach white without a hard channel clip.
vec3 filmCurve(vec3 value) {
    vec3 x=mix(value,vec3(dot(value,lumaWeights)),.20);
    vec3 scaled=min(x,vec3(65504))/.18;
    vec3 y=scaled*sqrt(scaled);
    y=y/(y+vec3(.82/.18));
    float shoulder=smoothstep(.45,4.0,max(value.r,max(value.g,value.b)));
    return clamp(mix(vec3(dot(y,lumaWeights)),y,1.25-.20*shoulder),0.0,1.0);
}

// A linear midrange keeps authored hues stable. Compress highlights by peak
// channel, then gradually let very bright emitters tend towards white.
vec3 tone(vec3 x) {
    float peak=max(x.r,max(x.g,x.b));
    const float start=.63;
    if (peak<=start) return x;
    float h=peak-start;
    float mapped=start+h*(1.0-start)/(1.0-start+h);
    vec3 scaled=x*(mapped/peak);
    return mix(scaled,vec3(mapped),h/(h+4.0));
}
vec3 toScreen(vec3 c) {
    return mix(12.92*c,1.055*pow(max(c,vec3(0)),vec3(1.0/2.4))-.055,greaterThan(c,vec3(.0031308)));
}
vec4 finishColor(vec3 c) {
    c*=grading.x*(1.0-grading.z*smoothstep(.28,1.85,dot(clip,clip)));
    c*=balance.xyz;
    float l=dot(c,lumaWeights);
    c=max(vec3(0),mix(vec3(l),c,grading.w));
    if (balance.w!=1.0)
        c*=pow(max(l,.0001)/.18,balance.w-1.0);
    if (lookAmount<0.0) c=max(vec3(0),transformLook(c));
    c=toScreen(filmic?filmCurve(c):tone(c));
    if (lookAmount>0.0) c=transformLook(c);
    float dither=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))-.5;
    return vec4(c+dither/255.0,1.0);
}
