uniform mat4 viewProjection;
uniform vec3 eye;
uniform int sectors;
uniform int rings;
uniform float extent;
uniform vec4 tide;
uniform vec4 waves[4];
out vec3 world;
out vec2 slope;

void main() {
    // Logarithmic spacing gives the nearest ripples geometric parallax.
    float angle=6.28318531*float(gl_VertexID%sectors)/float(sectors);
    float t=float(gl_VertexID/sectors)/float(rings);
    float radius=6.0*(exp(log(1.0+extent/6.0)*t)-1.0);
    vec2 xz=eye.xz+radius*vec2(cos(angle),sin(angle));
    vec3 wave=vec3(0);
    for (int i=0;i<4;++i) {
        vec4 w=waves[i];
        float phase=dot(w.xy,xz)+w.z;
        wave+=w.w*vec3(sin(phase),w.xy*cos(phase));
    }
    wave*=1.0-smoothstep(70.0,240.0,radius/tide.z);
    slope=wave.yz;
    world=vec3(xz.x,tide.x+wave.x,xz.y);
    gl_Position=viewProjection*vec4(world,1.0);
}
