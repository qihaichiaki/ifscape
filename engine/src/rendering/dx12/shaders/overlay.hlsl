struct QuadVertex {
    float3 position;
    float2 uv;
    float4 tint;
    float2 local;
    float2 extent;
    float mode;
};
struct Varyings {
    float4 pos : SV_Position;
    float2 uv : TEXCOORD0;
    float4 tint : COLOR0;
    float2 local : TEXCOORD1;
    nointerpolation float2 extent : TEXCOORD2;
    nointerpolation float mode : TEXCOORD3;
};
struct Ellipse {
    float4 shape;
    float4 energy;
};
StructuredBuffer<QuadVertex> vertices : register(t0);
StructuredBuffer<Ellipse> lights : register(t1);
SamplerState linearClamp : register(s0);
SamplerState pointClamp : register(s1);
cbuffer Args : register(b1) {
    float2 scale;
    uint sheet, nearest, lightCount;
};
Varyings QuadVS(uint id : SV_VertexID) {
    QuadVertex v = vertices[id];
    Varyings o;
    o.pos = float4(v.position.xy * scale + float2(-1, 1), 1 - v.position.z, 1);
    o.uv = v.uv;
    o.tint = v.tint;
    o.local = v.local;
    o.extent = v.extent;
    o.mode = v.mode;
    return o;
}
float4 QuadPS(Varyings i) : SV_Target {
    Texture2D<float4> image = ResourceDescriptorHeap[sheet];
    float4 texel = nearest ? image.SampleLevel(pointClamp, i.uv, 0) : image.Sample(linearClamp, i.uv);
    float4 frag = texel * i.tint;
    float style = i.mode;
    if (style > 0) {
        float2 q = abs(i.local - 0.5) * i.extent - i.extent * 0.5 + style;
        float d = length(max(q, 0)) + min(max(q.x, q.y), 0.0) - style;
        frag.a *= 1.0 - smoothstep(-0.8, 0.8, d);
    } else if (style < -4.5) {
        float2 p = abs((i.local - 0.5) * i.extent);
        float d;
        if (style < -5.5) {
            d = length(float2(max(0.0, p.x - i.uv.y), p.y)) - i.uv.x;
        } else {
            p.x = (i.local.x - 0.5) * i.extent.x;
            float2 tip = float2(cos(i.uv.y), sin(i.uv.y));
            float r = i.extent.x * 0.5 - i.uv.x - 1.5;
            d = (p.x * tip.y >= p.y * tip.x ? abs(length(p) - r) : length(p - tip * r)) - i.uv.x;
        }
        float edge = max(0.18, 0.6 * fwidth(d));
        frag.a *= 1 - smoothstep(-edge, edge, d);
    } else if (style <= -3.0) {
        frag.rgb = lerp(frag.rgb, 1.0, -style - 3.0);
    } else if (style < -1.5) {
        frag.a *= 1 - smoothstep(0.02, 0.5, length(i.local - 0.5));
    } else if (style < -0.5) {
        frag = float4(i.tint.rgb, i.tint.a * texel.r);
    }
    return frag;
}
float4 LightPS(Varyings i) : SV_Target {
    float2 p = i.local * i.extent;
    float3 local = 0;
    for (uint k = 0; k < lightCount; ++k) {
        Ellipse light = lights[k];
        float2 delta = (p - light.shape.xy) * light.shape.zw;
        float weight = saturate(1.0 - dot(delta, delta));
        local += light.energy.rgb * (weight * weight);
    }
    return float4(lerp(1.0, lerp(i.tint.rgb, 1.0, min(local, 1.0)), i.tint.a), 1.0);
}
