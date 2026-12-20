in vec2 clip;
uniform sampler2D source;
uniform sampler2D history;
uniform sampler2D motion;
uniform sampler2DMS motionSamples;
uniform int coverage;
uniform int age;
uniform vec2 jitter;
out vec4 frag;

// Bound bright specular samples before reconstruction. In this reversible
// YCoCg representation a short history of hot pixels cannot dominate an edge.
vec3 encode(vec3 c) {
    c=max(c,vec3(0));
    float y=dot(c,vec3(.25,.5,.25));
    return vec3(y,.5*(c.r-c.b),c.g-y)/(1.0+.125*y);
}
vec3 decode(vec3 c) {
    vec3 light=vec3(c.x+c.y-c.z,c.x+c.z,c.x-c.y-c.z)/max(1.0-.125*c.x,1.0/17.0);
    return clamp(light,vec3(0),vec3(128));
}
vec4 nearer(vec4 closest,vec4 candidate) {
    if (candidate.w>0.0 && (closest.w==0.0 || candidate.w<closest.w)) return candidate;
    return closest;
}
vec3 clipBox(vec3 lo,vec3 hi,vec3 color) {
    vec3 center=.5*(lo+hi);
    vec3 offset=color-center;
    vec3 d=abs(offset)/(.5*(hi-lo)+vec3(.0001));
    return center+offset/max(1.0,max(d.x,max(d.y,d.z)));
}
// Merge the positive pair of a sharp cubic kernel on each axis. Omit the
// four tiny diagonal lobes and normalize the five remaining bilinear taps.
vec3 reproject(vec2 uv,vec2 size) {
    vec2 p=uv*size-.5;
    vec2 f=fract(p);
    vec2 left=-.82*f*(1.0-f)*(1.0-f);
    vec2 right=-.82*f*f*(1.0-f);
    vec2 pair=vec2(1)-left-right;
    vec2 w=vec2(1)-f*f*(2.18-1.18*f);
    vec2 base=floor(p)+.5;
    vec2 middle=(base+1.0-w/pair)/size;
    vec2 a=(base-1.0)/size, b=(base+2.0)/size;
    vec3 c=encode(texture(history,middle).rgb)*(pair.x*pair.y);
    c+=encode(texture(history,vec2(a.x,middle.y)).rgb)*(left.x*pair.y);
    c+=encode(texture(history,vec2(b.x,middle.y)).rgb)*(right.x*pair.y);
    c+=encode(texture(history,vec2(middle.x,a.y)).rgb)*(left.y*pair.x);
    c+=encode(texture(history,vec2(middle.x,b.y)).rgb)*(right.y*pair.x);
    return c/(pair.x+pair.y-pair.x*pair.y);
}
void main() {
    vec2 uv=clip*.5+.5;
    ivec2 size=textureSize(source,0);
    ivec2 pixel=ivec2(gl_FragCoord.xy);
    vec4 center=vec4(0);
    bool fading=false;
    if (coverage>1) {
        for (int i=0;i<coverage;++i) {
            vec4 tap=texelFetch(motionSamples,pixel,i);
            fading=fading || tap.w<0.0;
            tap.w=abs(tap.w);
            center=nearer(center,tap);
        }
    } else center=texelFetch(motion,pixel,0);
    vec3 fresh=texelFetch(source,pixel,0).rgb;
    frag=vec4(fresh,center.w);
    if (center.z<0.0) return;
    // Dilate over silhouettes without towing a stationary background along
    // with a rapidly moving foreground object.
    vec4 v=center;
    if (coverage==1) {
        v=nearer(center,textureOffset(motion,uv,ivec2(1,0)));
        v=nearer(v,textureOffset(motion,uv,ivec2(-1,0)));
        v=nearer(v,textureOffset(motion,uv,ivec2(0,1)));
        v=nearer(v,textureOffset(motion,uv,ivec2(0,-1)));
        if (distance(v.xy,center.xy)>1.5) v=center;
    }
    frag.w=v.w;
    if (age==1 || v.z<=0.0) return;
    vec2 oldUV=uv+v.xy/vec2(size);
    if (any(greaterThan(abs(oldUV-.5),vec2(.5)))) return;
    // Test the four actual depth samples. Filtered depths can form surfaces
    // in thin air between a near foreground and a far background.
    vec4 error=abs(textureGather(history,oldUV,3)-v.z);
    float closest=min(min(error.x,error.y),min(error.z,error.w));
    bool matched=closest<=max(.012,v.z*.024);

    vec3 mean=vec3(0),squares=vec3(0),lo=vec3(64),hi=vec3(-64),sum=vec3(0);
    float weight=0.0, first=0.0, second=0.0;
    for (int y=-1;y<=1;++y) for (int x=-1;x<=1;++x) {
        ivec2 at=clamp(pixel+ivec2(x,y),ivec2(0),size-1);
        vec3 s=encode(texelFetch(source,at,0).rgb);
        second=max(second,min(s.x,first)); first=max(first,s.x);
        mean+=s;
        squares+=s*s;
        lo=min(lo,s);
        hi=max(hi,s);
        vec2 delta=vec2(x,y)-jitter;
        float w=exp2(-5.0*dot(delta,delta));
        if (fading) {
            // Binomial weights cancel the residual two-pixel pattern. Reject
            // adjacent non-fading surfaces and depth discontinuities.
            w=(x==0?2.0:1.0)*(y==0?2.0:1.0);
            if (x!=0 || y!=0) {
                float d=texelFetch(motionSamples,at,0).w;
                if (d>=0.0 || abs(d+center.w)>max(.025,center.w*.025)) w=0.0;
            }
        }
        weight+=w;
        sum+=s*w;
    }
    mean*=1.0/9.0;
    vec3 sigma=sqrt(max(squares*(1.0/9.0)-mean*mean,vec3(0)));
    float speed=length(v.xy);
    float fast=smoothstep(.25,10.0,speed);
    vec3 extent=mix(2.2,1.12,fast)*sigma;
    vec3 previous=reproject(oldUV,vec2(size));
    vec3 bounded=clipBox(max(lo,mean-extent),min(hi,mean+extent),previous);
    vec3 current=coverage>1?encode(fresh):mix(encode(fresh),sum/weight,smoothstep(.0,.5,speed));
    if (fading) current=sum/weight;
    // Clamp a lone hot sample against the second brightest supporting
    // footprint. Two or more bright samples retain the original range.
    float moving=smoothstep(.03,.35,speed);
    float cap=max(coverage>1?mix(.5,.22,moving):.5,mix(second,first,.41));
    current*=min(1.0,cap/max(.00001,current.x));
    if (coverage>1) {
        vec3 related=mix(current,mean,.19*moving/(1.0+6.0*max(0.0,mean.x-current.x)));
        float distanceToCurrent=abs(current.x-bounded.x);
        bounded=mix(bounded,current,moving*smoothstep(.10,.45,distanceToCurrent));
        current=related;
    } else {
        float mismatch=smoothstep(.38,.80,abs(current.x-bounded.x));
        bounded=mix(bounded,current,mismatch*smoothstep(.1,.90,speed));
    }
    // Subpixel slats can miss every tested depth at a new sample position.
    // Only retain clipped color for a slow mismatch. Disocclusions at speed
    // receive the reconstructed current sample, with no history weight.
    float visibility=matched?1.0:.85*(1.0-smoothstep(.25,2.0,speed));
    float confidence=visibility*(1.0-smoothstep(.035,.35,length(previous-bounded)));
    float trust=coverage>1?mix(.925-.155*moving,.25,smoothstep(.05,1.5,speed)):mix(.925,.56,smoothstep(.05,.75,speed));
    float blend=min(1.0-1.0/float(age),trust)*confidence;
    frag.rgb=decode(mix(current,bounded,blend));
}
