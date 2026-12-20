// Octahedral unit normals in a pair of 16-bit UNORM channels.
vec2 foldOct(vec2 p) {
    return (1.0-abs(p.yx))*mix(vec2(-1),vec2(1),greaterThanEqual(p,vec2(0)));
}
vec2 encodeOct(vec3 n) {
    vec2 p=n.xy/max(dot(abs(n),vec3(1)),1.e-8);
    return (n.z<0.0?foldOct(p):p)*.5+.5;
}
vec3 decodeOct(vec2 texel) {
    vec2 p=texel*2.0-1.0;
    vec3 n=vec3(p,1.0-abs(p.x)-abs(p.y));
    if (n.z<0.0) n.xy=foldOct(n.xy);
    return normalize(n);
}
