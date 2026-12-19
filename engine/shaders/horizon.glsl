// Shared boundary condition for the sky, distant geometry and the sea.
// The forward-scattered lobe follows the light. Grazing rays away from it
// are cooler, so a warm sunset does not turn the whole horizon yellow.
uniform vec3 sky;
vec3 airLight(vec3 ray,vec3 axis,vec3 direct,vec3 horizon,float depth) {
    float altitude=max(0.0,ray.y);
    float toward=clamp(dot(ray,axis),0.0,1.0);
    float forward=pow(toward,6.0);
    vec3 anchor=mix(horizon,mix(sky,horizon,.40+.60*forward),clamp(depth,0.0,1.0));
    vec3 high=mix(sky,sky*vec3(.39,.55,.73),smoothstep(.21,.91,altitude));
    vec3 color=mix(anchor,high,1.0-exp(-altitude*10.4));
    color+=direct*(.044*pow(toward,9.0)+.108*pow(toward,80.0)+.38*pow(toward,640.0));
    return color;
}
