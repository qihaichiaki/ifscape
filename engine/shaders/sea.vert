uniform mat4 viewProjection;
uniform vec3 eye;
uniform int sectors;
uniform int rings;
uniform float extent;
uniform vec4 tide;
out vec3 world;
out vec2 slope;

void swell(inout vec3 wave,vec2 p,vec2 axis,float lengthM,float amplitude,float offset) {
    float k=6.28318531/lengthM;
    float phase=dot(axis,p)*k-tide.w*sqrt(9.81*k)+offset;
    wave+=amplitude*vec3(sin(phase),k*axis*cos(phase));
}
void main() {
    // Logarithmic spacing gives the nearest ripples geometric parallax.
    float angle=6.28318531*float(gl_VertexID%sectors)/float(sectors);
    float t=float(gl_VertexID/sectors)/float(rings);
    float radius=6.0*(exp(log(1.0+extent/6.0)*t)-1.0);
    vec2 xz=eye.xz+radius*vec2(cos(angle),sin(angle));
    vec2 p=xz/tide.z;
    vec3 wave=vec3(0);
    swell(wave,p,vec2(.28,-.96),21.0,.50,0.0);
    swell(wave,p,vec2(.8,.6),13.0,.29,2.2);
    swell(wave,p,vec2(-.62,-.78),8.3,.17,4.2);
    swell(wave,p,vec2(-.2,-.98),4.1,.10,1.2);
    wave*=tide.y*(1.0-smoothstep(70.0,240.0,radius/tide.z));
    slope=wave.yz/tide.z;
    world=vec3(xz.x,tide.x+wave.x,xz.y);
    gl_Position=viewProjection*vec4(world,1.0);
}
