uniform sampler3D noiseVolume;
uniform vec3 weather; // cover, scale, world seconds
vec3 airMass(vec3 p) {
    return (p-vec3(8.7,0,2.3)*weather.z)/weather.y;
}
float humidity(vec2 xz) {
    vec3 samplePoint=vec3(xz.x*.00019,.135,xz.y*.00019);
    return textureLod(noiseVolume,samplePoint,0.0).r;
}
float cloudShadow(vec3 point,vec3 sunDir) {
    if (weather.x<=.0) return 1.0;
    vec3 q=airMass(point);
    vec2 at=q.xz+sunDir.xz*((695.0-q.y)/max(.12,sunDir.y));
    float amount=smoothstep(.48,.73,humidity(at)+(weather.x-.55)*.65);
    return 1.0-amount*.46;
}
