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
    float l=dot(c,vec3(.2126,.7152,.0722));
    c=tone(max(vec3(0),mix(vec3(l),c,grading.w)));
    float dither=fract(52.982*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))-.5;
    return vec4(toScreen(c)+dither/255.0,1.0);
}
