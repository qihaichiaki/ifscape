float reflectionAmount(DrawData item, float rough) {
    if (!frame.reflected.x || (item.flags.y & (Transparent | Unlit))) return 0;
    float ceiling = frame.reflection.z;
    float fade = 1 - smoothstep(.78 * ceiling, ceiling, rough);
    float finish = 1 - smoothstep(.68, .95, rough);
    return max(item.properties.w * finish, frame.reflection.x * fade);
}
float4 incident(float4 value, bool through) {
    if (through) return float4(value.rgb, 1);
    float confidence = value.a > 0 ? 1 - smoothstep(.78, 1.0, value.a / frame.reflection.y) : 0;
    return float4(value.rgb,1)*confidence;
}
float4 incidentLine(int2 p, bool vertical, bool through) {
    uint3 ids = through ? frame.transmitted.xyz : frame.reflected.xyz;
    Texture2D<float4> color = ResourceDescriptorHeap[ids.x];
    Texture2D<float4> guide = ResourceDescriptorHeap[ids.y];
    Texture2D<float4> filtered = ResourceDescriptorHeap[ids.z];
    float4 receiver = guide[p];
    if (receiver.z <= 0) return 0;
    float depth = receiver.z;
    float rough = receiver.w;
    float4 central = color[p];
    float4 sum = vertical ? filtered[p] : incident(central,through);
    // The projected footprint grows with the length of the reflected
    // path. A rough surface touching the object still has a sharp contact.
    float t = central.a > 0 ? central.a : depth;
    float projected = .5 * frame.screen.y * length(frame.vp[1].xyz);
    float scale = frame.ground.w ? t : t / max(.0001,depth+t);
    float width = min(22, .54 * max(0,rough*rough-.006) * projected * scale);
    if (width < .7) return sum;
    int2 lo = int2(frame.raster.xy), hi = lo + int2(frame.screen.xy);
    int2 axis = vertical ? int2(0,1) : int2(1,0);
    float3 n = decodeNormal(receiver.xy);
    float left = guide[max(p-axis,lo)].z;
    float right = guide[min(p+axis,hi-1)].z;
    // A planar receiver has a linear *reciprocal* depth in perspective.
    // Pick the one-sided slope on the same surface at a silhouette.
    bool forward = abs(right-depth) < abs(left-depth);
    float nearZ = forward ? right : left;
    float slope = nearZ > 0 ? (forward ? 1 : -1) * (nearZ-depth)/(frame.ground.w ? depth : nearZ) : 0;
    float area = 1;
    int radius = int(ceil(width));
    [loop]
    for (int k=-radius; k<=radius; ++k) {
        if (k==0) continue;
        int2 q = p+axis*k;
        if (any(q < lo) || any(q >= hi)) continue;
        float4 other = guide[q];
        if (other.z <= 0) continue;
        float expected = frame.ground.w ? depth*(1+slope*k) : depth;
        float residual = abs(other.z*(frame.ground.w ? 1 : 1-slope*k) - expected) / depth;
        if (residual > .03) continue;
        float similarity = saturate(dot(n,decodeNormal(other.xy)));
        float dr = 8 * (other.w-rough);
        float r = k/width;
        float falloff = exp2(-2.2*r*r - dr*dr - (1-similarity)*20 - residual*80);
        float weight = falloff * saturate(width+.5-abs(k));
        area += weight;
        sum += (vertical ? filtered[q] : incident(color[q],through)) * weight;
    }
    return sum / area;
}
