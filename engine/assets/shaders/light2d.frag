in vec4 tint;
in vec2 coord;
flat in vec2 size;
uniform int count;
uniform vec4 ellipse[12];   // center.xy, inverse radii.zw in logical pixels
uniform vec3 energy[12];
out vec4 frag;
void main() {
    vec2 pixel = coord * size;
    vec3 local = vec3(0.0);
    for (int i = 0; i < count; ++i) {
        vec2 delta = (pixel - ellipse[i].xy) * ellipse[i].zw;
        float weight = max(0.0, 1.0 - dot(delta,delta));
        local += energy[i] * (weight * weight);
    }
    // Multiplied into the existing RGB. Light restores the original
    // texture detail in each channel. It cannot bleach a dark silhouette.
    vec3 factor = mix(tint.rgb, vec3(1.0), min(local,vec3(1.0)));
    frag = vec4(mix(vec3(1.0), factor, tint.a), 1.0);
}
