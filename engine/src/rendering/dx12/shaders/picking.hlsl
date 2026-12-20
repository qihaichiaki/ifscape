#include "world.hlsl"

StructuredBuffer<uint> pickOwners : register(t6);

// The ordinary MeshVS drives skinning, morphs, wind and indirect placements.
// Preserve the draw slot as well as its owner so the hit names the real LOD,
// material and selected node, even when many primitives share a transform.
uint2 PickMeshPS(Vertex i, bool incoming : SV_IsFrontFace) : SV_Target {
    // Derivatives come from this triangle's interpolants, including helper
    // lanes at silhouettes and punched-out texels. Adjacent depth pixels can
    // instead belong to a wall behind the triangle, or be empty altogether.
    float3 face = cross(ddx_fine(i.world), ddy_fine(i.world));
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
    // Read the winning depth from the DSV in PickPointCS. Reuse the other
    // ID channel for two signed octahedral coordinates. Zero means no plane.
    float span = dot(abs(face),1);
    if (!(span > 1e-24)) return uint2(drawId+1, 0);
    face *= (dot(face, eyeVector(i.world)) < 0 ? -1.0 : 1.0) / span;
    float2 oct = face.z < 0 ? octFold(face.xy) : face.xy;
    uint2 packed = uint2(round(oct * 32767.0) + 32768.0);
    return uint2(drawId + 1, packed.x | (packed.y << 16));
}
