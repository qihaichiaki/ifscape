// Shared by scene.hpp and DXC. The render thread supplies packed, column-major
// data, with no implicit padding or compiler-specific bool fields.
struct SceneData {
    float4x4 vp;
    float4x4 inverseVP;
    float4 eyeTime;
    float4 sunDir;
    float4 sunLight;
    float4 sky;
    float4 horizon;
    float4 ground;
    float4 ambient;
    float4 fogWind;
    float4 grade;
    float4 balance;
    float4 screen;
    float4 display;      // output viewport size, render / output pixel counts
    float4 mist;
    float4 mistTint;
    float4 clouds;
    float4 cloudInk;      // illustrated sky fill tint, amount
    uint4 weather;       // density volume, view, water, cloud shadow
    float4 cloudMap;     // solar projection centre xz, half width, sea height
    uint4 airLUT;        // sun transmittance, multiple scattering, view volume, path transmittance
    float4 airGas;       // molecular and aerosol densities, ozone, aerosol phase asymmetry
    float4 airScale;     // kilometres per unit, sea level, multiple scattering gain, sky lighting
    float4 airView;      // camera altitude, horizon cosine, horizon elevation, diffuse table slot
    float4 night;
    uint4 counts;
    uint4 probes;        // first local, total, DFG table, reserved
    float4 traceSettings; // shadow softness, scene distance, ambient radius, scattering lights
    uint4 rayBudget;     // adaptive shadow taps (zero = fixed), AO taps, volume width and height
    float4x4 previousVP;
    float4 previousWind;  // wind xy, time, history age
    float4 raster;        // viewport origin, jitter in pixels
    float4 lens;          // near, far, sharpness, frame
    uint4 lightGrid;      // columns, rows, words, mask SRV
    uint4 contact;        // depth, surface normals, visibility, scratch
    float4 reflection;   // strength, ray length, roughness threshold, material ramp phase
    uint4 reflected;     // incident radiance, receiver surface, filter, other radiance rays
    uint4 transmitted;   // refracted radiance, receiver, filter, active draw count
    float4 focusRegion;   // world center and radius in metres
    uint4 photons;        // surface flux table, capacity mask, rays per side, 16-bit blend
    float4 lookLow;       // minimum input, signed amount
    float4 lookScale;     // inverse range, volume SRV
    float4 fieldOrigin;   // first probe, normal bias in cell units
    float4 fieldSpacing;  // spacing xyz, inverse visibility range
    uint4 fieldSize;      // probe counts, raw SRV
    float4 fieldMix;      // blend, intensity, taps per texel, ray cone diameter
    uint4 decals;         // raw SRV, count, ordered index byte offset, projector byte offset
    float4 planes[6];
    float4 breeze;        // gust, previous gust, contact count, previous count
    float4 brushExtent, oldBrushExtent; // lower and upper XZ bounds of the trail
    float4 brushes[16];   // pairs of xyz/radius and horizontal motion/push
    float4 oldBrushes[16];
    float4 cutaway;        // relative midpoint, clear radius
    float4 cutawaySize;    // half height, feather, squared far bound
};

struct MotionData {
    float4x4 object;
    float4 surface;       // sway, ground morph, valid, may move
    uint4 morph;
    uint4 skin;
};

struct PostData {
    uint hdr, glow, depth, glass;
    uint foreground, background, support, span;
    float radius, reach, invFocusFar;
    uint volume;
    uint reconstructed, meter;
    float invFocusNear;
};

struct FinishData {
    float4 coat; // weight, roughness, normal scale, dielectric F0
    float4 brush; // anisotropy, cos(rotation), sin(rotation), IOR
    uint4 maps; // coat weight, coat roughness, coat normal, anisotropy
    float4 absorption; // linear color after the distance in w, zero w disables
    float refraction, thickness;
    uint refractionMap, reserved;
    float4 sheen; // linear color and perceptual roughness
    uint4 sheenMaps; // sRGB color, roughness in alpha
    uint4 illustration; // mode, threshold map, matcap, shade ramp
    float4 shade;       // linear shade tint and strength
    float4 ink;         // linear ink color and opacity
    float4 ramp;        // threshold, half-width, highlight, rim light
    float4 accents;     // ink width, matcap intensity, sun ray start, reserved
};
struct DrawData {
    float4x4 object;
    float4x4 node;
    float3 center;
    uint finish;         // 1-based row in the optional material table
    float4 halfBox;
    float4 factor;
    float4 tint;
    float4 emission;
    float4 pbr;          // metallic, roughness, normal scale, occlusion
    float4 mapping;
    float4 properties;   // cutoff, sway, transmission, planar mirror
    float4 distances;    // start, end, fade in, fade out
    float4 detail;       // proximity, coverage, ground morph, height blend
    float4 groundScale;
    float4 groundExtent;
    uint4 maps;          // albedo, metal/rough, normal, glow
    uint4 geometry;      // raw SRV, vertex byte offset, index byte offset, index count
    uint4 indexView;     // GPU address low/high, bytes, DXGI_FORMAT
    uint4 flags;         // occlusion map, surface bits, skin offset, placement SRV
    uint4 range;         // placements, first visible slot, vertex count, first placement job
    uint4 morph;         // float offsets for position, normal, tangent and stride
    uint4 trace;         // BLAS address low/high, instance offset, dynamic vertex base
};

struct SceneLight {
    float4 origin;
    float4 energy;
    float4 axis;
    float4 volume;
    float4 cookieU;       // horizontal projection, emitter radius
    float4 cookieV;
};
struct ProbeData {
    float4x4 local;
    float4 halfFade;
    float4 info;         // strength, maximum mip, parallax, priority
    float4 mapInfo;      // cubemap view, sky visibility
    float4 sh[9];
};
struct PlacementJob {
    uint drawId;
    uint first;
};
struct ClusterJob {
    uint drawId;
    uint base;
    uint first;
    float stretch;
};
static const uint NoOffset = 0xffffffffu;
// Each stream has at most 2^20 placements. Reserve the high bit of
// InstanceContributionToHitGroupIndex for a batch in world coordinates.
static const uint WindTrace = 0x800000u;
static const uint TileSpan = 16u, DepthBands = 64u;
static const uint WorldBands = 128u;
static const uint TwoSided = 1u, Flipped = 2u, Unlit = 4u, Transparent = 8u;
static const uint CastShadow = 16u, ReceiveShadow = 32u, Terrain = 64u;
static const uint PoseTrace = 128u; // Shared BLAS in the actor's coordinate space.
static const uint Transmissive = 256u, VolumeBoundary = 512u;
static const uint Clustered = 1024u;
static const uint Illustrated = 2048u;
static const uint FiberAxis = 4096u;
static const uint Cutaway = 8192u;
static const uint Cel = 1u, Skin = 2u, Face = 3u, Hair = 4u, Eye = 5u, Foliage = 6u;
