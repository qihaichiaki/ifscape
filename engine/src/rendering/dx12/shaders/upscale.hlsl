#define IFSCAPE_UPSCALE
#include "temporal.hlsl"

// Resolve opaque HDR straight onto the output lattice. Both the camera
// jitter and motion are in render pixels. All history addresses, the
// reconstruction footprint and the movement thresholds are display pixels.
float4 UpscalePS(ScreenVertex i, out uint2 signal : SV_Target1) : SV_Target0 {
    Texture2D<float4> color = ResourceDescriptorHeap[colorId];
    Texture2D<float4> motion = ResourceDescriptorHeap[velocityId];
    Texture2D<float4> history = ResourceDescriptorHeap[historyId];
    Texture2D<uint2> signals = ResourceDescriptorHeap[signalId];
    float2 size = frame.display.xy;
    int2 edge = int2(size)-1;
    float2 ratio = rcp(frame.display.zw);
    float2 now = i.pos.xy;
    float2 site = i.uv * frame.screen.xy + frame.raster.zw;
    int2 high = int2(frame.screen.xy)-1;
    int2 p = clamp(int2(floor(site)),0,high);
    float4 center = motion[p];
    bool refracted = center.z < -1;
    center.z = previousDepth(center.z);
    bool fractional = center.w < 0;
    center.w = abs(center.w);
    // Sky is evaluated without jitter at each raster pixel. Never drag
    // the cloud layer through the motion of an unrelated foreground.
    if (center.w == 0) {
        float3 sky = color.SampleLevel(smoothClamp,i.uv,0).rgb;
        signal = 0;
        return float4(sky,0);
    }
    float3 lo = 64, hi = -64, sum = 0, mean = 0, square = 0;
    float3 wide = 0;
    float total = 0;
    float mass = 0, peak = 0, second = 0;
    float4 v = center;
    [unroll]
    for (int y=-1;y<=1;y++) {
        [unroll]
        for (int x=-1;x<=1;x++) {
            int2 cell = clamp(p + int2(x,y),0,high);
            float3 c = encode(color[cell].rgb);
            float4 sample = motion[cell];
            float2 d = (float2(p+int2(x,y))+.5-site) * ratio;
            float k = exp2(-5.1*dot(d,d));
            if (fractional) {
                k = exp2(-1.3*dot(d,d));
                if (sample.w >= 0 || abs(sample.w+center.w)>max(.025,.025*center.w)) k = 0;
            }
            if (dot(d,d)<2.5 && distance(center.xy,sample.xy)<1.5)
                v = nearer(v,sample);
            float2 delta = d/ratio;
            float broad = exp2(-2.45*dot(delta,delta));
            if (fractional) broad = k;
            wide += broad * c;
            total += broad;
            mass += k;
            sum += c*k;
            second = max(second,min(c.x,peak));
            peak = max(peak,c.x);
            mean += c;
            square += c*c;
            lo = min(lo,c);
            hi = max(hi,c);
        }
    }

    // Keep the actual subpixel locations until reconstruction. Averaging
    // coverage in render pixels first gives a twice-filtered silhouette.
    float2 velocity = v.xy*ratio;
    float speed = length(velocity);
    // A translating edge cannot accumulate as many different jitter phases.
    // Widen the footprint there and give more weight to the current frame.
    float moving = smoothstep(.05,.45,speed);
    bool subpixels = sampleCount>1 && !fractional;
    if (subpixels) {
        float sharp = lerp(6.75,4.5,moving);
        Texture2DMS<float4> raster = ResourceDescriptorHeap[rasterId];
        int2 base = int2(floor(site-.5));
        mass = 0;
        sum = 0;
        [loop]
        for (uint s=0; s<sampleCount; s++) {
            float2 offset = raster.GetSamplePosition(s);
            [unroll]
            for (int j=0; j<4; j++) {
                int2 cell = base + int2(j&1,j>>1);
                float2 d = (float2(cell)+.5+offset-site)*ratio;
                float k = exp2(-sharp*dot(d,d));
                float3 c = encode(raster.Load(clamp(cell,0,high),s).rgb);
                lo = min(lo,c);
                hi = max(hi,c);
                sum += c*k;
                mass += k;
            }
        }
    }
    float3 current = sum/max(mass,.0001);
    // Avoid single extreme radiance samples dominating many subpixels.
    float limit = max(.65,lerp(second,peak,.68));
    current *= min(1,limit/max(.00001,current.x));
    float2 old = now + velocity;
    float support = clamp(mass * (subpixels ? lerp(1.8/sampleCount,1,moving) : 1),.008,1);
    float confidence = support;
    uint missing = 0;
    float3 spatial = wide/max(.0001,total);
    if (subpixels) spatial = current;
    float3 result = spatial;
    if (frame.previousWind.w > 1 && v.z > 0 && all(old>=0) && all(old<size)) {
        float2 scale = rcp(size);
        float4 z = history.GatherAlpha(smoothClamp,coord(old,scale));
        float4 dz = abs(z-v.z);
        float tolerance = max(.012,.024*v.z);
        bool matched = min(min(dz.x,dz.y),min(dz.z,dz.w)) <= tolerance;
        bool covered = max(max(dz.x,dz.y),max(dz.z,dz.w)) <= tolerance;
        float3 prior = reconstruct(history,old,scale);
        mean /= 9;
        float3 sigma = sqrt(max(0,square/9-mean*mean));
        float motionFactor = smoothstep(.15,8,speed);
        float3 width = sigma * lerp(2.55,1.35,motionFactor);
        float3 clipped = clipBox(max(lo,mean-width),min(hi,mean+width),prior);
        float disagreement = length(clipped-prior);
        float confidenceLimit = lerp(8,1.25,smoothstep(.02,.6,speed));
        float trust = matched ? 1 : 0;
        trust *= 1 - smoothstep(.04,.5,disagreement);
        if (!covered) trust *= 1-.54*motionFactor;
        uint2 priorStats = signals[int2(old)];
        float distanceToOld = abs(history[int2(old)].a - v.z);
        bool coherent = distanceToOld < .085*v.z && speed < 1.2;
        if (coherent) {
            float outlier = max(lo.x-prior.x,prior.x-hi.x);
            int2 q = int2(old);
            if (outlier > .018) {
                missing = min(7u,priorStats.y+1);
                float4 neighbors = float4(
                    encode(history[clamp(q+int2(2,0),0,edge)].rgb).x,
                    encode(history[clamp(q+int2(-2,0),0,edge)].rgb).x,
                    encode(history[clamp(q+int2(0,2),0,edge)].rgb).x,
                    encode(history[clamp(q+int2(0,-2),0,edge)].rgb).x);
                bool uniformFlash = all(neighbors<lo.x-.025) || all(neighbors>hi.x+.025);
                if (uniformFlash) missing = 7;
            }
            float retain = (1 - smoothstep(3,6,float(missing))) * (1-smoothstep(.6,1.2,speed));
            trust = lerp(trust,1,retain);
            clipped.x = lerp(clipped.x,prior.x,retain);
        }
        if (distanceToOld>.085*v.z) trust=0;
        float historyMass = min(confidenceLimit,priorStats.x/16.)*trust;
        if (refracted) historyMass *= 1-revealed(v.z,history[int2(old)].a);
        float contrast = abs(current.x-clipped.x);
        historyMass *= 1 - smoothstep(.28,.87,contrast)*motionFactor;
        float unstable = max(smoothstep(.75,3,speed),1-smoothstep(0,.45,historyMass));
        if (distanceToOld>.095*v.z) unstable=1;
        current = lerp(current,spatial,unstable*.82);
        confidence += historyMass;
        result = lerp(current,clipped,historyMass/confidence);
    }
    signal = uint2(round(min(15,confidence)*16),missing);
    return float4(decode(result),v.w);
}
