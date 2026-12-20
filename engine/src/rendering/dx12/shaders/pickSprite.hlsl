#include "overlay.hlsl"

uint2 PickSpritePS(Varyings i) : SV_Target {
    if (QuadPS(i).a < 1.0 / 255.0) discard;
    uint3 key = uint3(round(i.tint.rgb * 255.0));
    return uint2(0x80000000u | key.r | (key.g << 8) | (key.b << 16), 0);
}
