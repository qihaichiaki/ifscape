#include "reflection_normal.glsl"
uniform sampler2D signalMap,radiiMap,normalMap,weightMap,fallbackMap;
uniform vec2 stepAxis;
out vec4 frag;

float radiusAt(ivec2 pixel) {
    return (texelFetch(radiiMap,pixel,0).r*255.0-1.0)*.25;
}
vec4 gatherReflection(ivec2 at,float radius) {
    vec4 total=texelFetch(signalMap,at,0);
    if (radius<=.65) return total;
    ivec2 size=textureSize(signalMap,0);
    vec3 n=decodeOct(texelFetch(normalMap,at,0).rg);
    // One bilinear lookup spans a pair of neighboring samples. Keep the
    // spacing at two pixels through a 32px half-width to avoid bands.
    float sum=1.0;
    float stride=max(2.0,radius/16.0);
    int taps=min(16,int(ceil(radius*.5)));
    for (int i=0;i<taps;++i) {
        float span=(float(i)+.75)*stride;
        float u=span/max(1.0,radius);
        float weight=2.0*exp2(-3.3*u*u);
        for (int s=-1;s<=1;s+=2) {
            vec2 pixel=gl_FragCoord.xy+float(s)*span*stepAxis;
            ivec2 coord=clamp(ivec2(pixel),ivec2(0),size-1);
            float neighbor=radiusAt(coord);
            if (neighbor<0.0) continue;
            vec3 normal=decodeOct(texelFetch(normalMap,coord,0).rg);
            float w=weight*smoothstep(.91,.998,dot(n,normal));
            float ratio=(min(neighbor,radius)+1.0)/(max(neighbor,radius)+1.0);
            w*=smoothstep(.09,.58,ratio);
            total+=w*textureLod(signalMap,pixel/vec2(size),0.0);
            sum+=w;
        }
    }
    return total/sum;
}
void main() {
    ivec2 at=ivec2(gl_FragCoord.xy);
    float radius=radiusAt(at);
    frag=vec4(0);
    if (radius<0.0) return;
    vec4 hit=gatherReflection(at,radius);
    if (stepAxis.x!=0.0) {
        frag=hit;
        return;
    }
    // Filter incoming radiance and confidence, never the receiver's own
    // material response. Metals of different colors can touch directly.
    vec3 gain=texelFetch(weightMap,at,0).rgb;
    vec3 fallback=texelFetch(fallbackMap,at,0).rgb;
    frag=vec4(hit.rgb*gain-fallback*hit.a,0);
}
