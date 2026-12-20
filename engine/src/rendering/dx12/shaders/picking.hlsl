#include "world.hlsl"

StructuredBuffer<uint> pickOwners : register(t6);

// The ordinary MeshVS drives skinning, morphs, wind and indirect placements.
// Preserve the draw slot as well as its owner so the hit names the real LOD,
// material and selected node, even when many primitives share a transform.
uint2 PickMeshPS(Vertex i, bool incoming : SV_IsFrontFace) : SV_Target {
    if (!pickOwners[drawId + 1]) discard; // unselectable particle geometry
    DrawData item = draws[drawId];
    bool front = incoming != ((item.flags.y & Flipped) != 0);
    if (!front && !(item.flags.y & TwoSided)) discard;
    // Tile origins are multiples of the 8x8 coverage pattern. Include the
    // letterbox inset so the exact pixels agree with a non-jittered frame.
    i.clip.xy += frame.raster.xy;
    coverage(i, item);
    float alpha = i.color.a;
    if (!(item.flags.y & Terrain)) alpha *= surfaceMap(item.maps.x, i.uv).a;
    if (alpha < item.properties.x || ((item.flags.y & Transparent) && alpha < 1.0 / 255.0)) discard;
    return uint2(drawId + 1, asuint(i.clip.z));
}
