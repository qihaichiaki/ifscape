in vec2 clip;
uniform sampler2D source;
uniform float knee;
out vec4 frag;

void main() {
    vec2 uv=clip*.5+.5;
    vec2 px=1.0/vec2(textureSize(source,0));
    // Overlapping footprints keep isolated highlights from blinking as they
    // cross a pixel. Threshold only the first mip, in scene-linear units.
    vec3 c=texture(source,uv).rgb*.25;
    c+=(texture(source,uv+px*vec2(1,1)).rgb+texture(source,uv+px*vec2(-1,1)).rgb+
        texture(source,uv+px*vec2(1,-1)).rgb+texture(source,uv-px).rgb)*.125;
    c+=(texture(source,uv+px*vec2(2,0)).rgb+texture(source,uv+px*vec2(-2,0)).rgb+
        texture(source,uv+px*vec2(0,2)).rgb+texture(source,uv+px*vec2(0,-2)).rgb)*.0625;
    if (knee>=0.0) {
        float peak=max(c.x,max(c.y,c.z));
        float s=.5*knee+.0001;
        float soft=clamp(peak-knee+s,0.0,2.0*s);
        c*=max(soft*soft/(4.0*s),peak-knee)/max(.0001,peak);
    }
    frag=vec4(c,1.0);
}
