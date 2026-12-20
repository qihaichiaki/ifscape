// The first 16 bytes contain the adaptation history and the most recent
// measurement. The next 256 pairs of uints form a weighted histogram in log2 light.
cbuffer Meter : register(b1) {
    uint source;
    uint background;
    uint2 offset;
    uint2 size;
    uint2 samples;
    float low;
    float high;
    float center;
    float minimumEV;
    float maximumEV;
    float seconds;
    float toLight;
    float toDark;
    uint reset;
    uint advance;
};
RWByteAddressBuffer meter : register(u0);
groupshared uint counts[256];
groupshared uint residuals[256];
groupshared float values[256];

[numthreads(16,16,1)]
void HistogramCS(uint2 xy : SV_DispatchThreadID, uint i : SV_GroupIndex) {
    counts[i]=0;
    residuals[i]=0;
    GroupMemoryBarrierWithGroupSync();
    if(all(xy<samples)) {
        // Stratify once, not once per frame. Regular decimation can sample
        // only the dark squares of a chequered surface at certain sizes.
        uint state=xy.x*1664525u+xy.y*1013904223u;
        state=(state^(state>>16))*2246822519u;
        float2 within=(float2(state & 65535u,state>>16)+.5)/65536;
        float2 uv=(xy+within)/samples;
        uint2 p=min(uint2(uv*size),size-1);
        Texture2D<float4> color=ResourceDescriptorHeap[source];
        float4 c=color[p+offset];
        if(background) {
            Texture2D<float4> image=ResourceDescriptorHeap[background];
            uint w,h;
            image.GetDimensions(w,h);
            c.rgb+=(1-c.a)*image[min(uint2(uv*float2(w,h)),uint2(w-1,h-1))].rgb;
        }
        float y=dot(c.rgb,float3(.2126,.7152,.0722));
        // Zero can be a fade or transparent padding. If every sample is
        // black the adaptation pass will hold the previous setting.
        if(y>=exp2(-16.0)) {
            float2 pos=(xy+.5)/samples*2-1;
            // Keep the mean position within each 1/8-stop bin. Splitting
            // a grey wall across two adjacent bins would let percentile
            // trimming bias it toward either bin centre. The maximum sum
            // is 512 * 512 * 256 * 63, below the limit of a uint.
            uint weight=uint(round(256*lerp(1.0,exp2(-3*dot(pos,pos)),center)));
            float bin=clamp((log2(y)+16)*8,0.0,255.99998);
            uint a=uint(bin);
            InterlockedAdd(counts[a],weight);
            InterlockedAdd(residuals[a],weight*uint(round(frac(bin)*63)));
        }
    }
    GroupMemoryBarrierWithGroupSync();
    if(counts[i]) {
        meter.InterlockedAdd(16+8*i,counts[i]);
        meter.InterlockedAdd(20+8*i,residuals[i]);
    }
}

[numthreads(256,1,1)]
void AdaptCS(uint i : SV_GroupIndex) {
    uint2 entry=meter.Load2(16+8*i);
    uint n=entry.x;
    meter.Store2(16+8*i,uint2(0,0));
    counts[i]=n;
    GroupMemoryBarrierWithGroupSync();
    // Inclusive prefix, followed by exact overlap with the percentile range.
    [unroll]
    for(uint stride=1;stride<256;stride*=2) {
        uint before=i>=stride ? counts[i-stride] : 0;
        GroupMemoryBarrierWithGroupSync();
        counts[i]+=before;
        GroupMemoryBarrierWithGroupSync();
    }
    float total=counts[255];
    float fraction=max(0.0,min(float(counts[i]),high*total)-max(float(counts[i]-n),low*total));
    float meanOffset=entry.y/(63.0*max(1u,n));
    values[i]=fraction*((i+meanOffset)/8-16);
    GroupMemoryBarrierWithGroupSync();
    [unroll]
    for(uint j=128;j>0;j/=2) {
        if(i<j)values[i]+=values[i+j];
        GroupMemoryBarrierWithGroupSync();
    }
    if(i==0) {
        float old=reset ? 0 : asfloat(meter.Load(advance ? 4 : 0));
        float logMean=values[0]/max(.001,total*(high-low));
        float target=clamp(total>0 ? log2(.18)-logMean : old,minimumEV,maximumEV);
        float halfLife=target<old ? toLight : toDark;
        float ev=reset||halfLife<=0 ? target : lerp(target,old,exp2(-seconds/max(.000001,halfLife)));
        meter.Store4(0,asuint(float4(old,clamp(ev,minimumEV,maximumEV),target,total>0 ? exp2(logMean) : 0)));
    }
}
