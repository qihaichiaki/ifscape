#pragma once

// Ifscape 0.5 · public game API. Optional 2D controls: <ifscape/platform2d.hpp>.
#include <glm/glm.hpp>
#include <nlohmann/json.hpp>
#include <array>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <string_view>
#include <vector>

namespace ifscape {
using Json = nlohmann::json;
using Vec2 = glm::vec2;
using Vec3 = glm::vec3;
using Vec4 = glm::vec4;
using Mat4 = glm::mat4;
using Color = Vec4; // sRGB, straight alpha, each channel 0..1
inline constexpr float dt = 1.f / 60.f;
inline constexpr const char* version = "0.5.0";

Color hex(std::string_view rgb, float opacity = 1.f);
struct Rect {
    float x{}, y{}, w{}, h{};
    bool contains(Vec2 p) const { return p.x >= x && p.x < x+w && p.y >= y && p.y < y+h; }
    Vec2 at(Vec2 fraction) const { return Vec2(x,y)+Vec2(w,h)*fraction; }
    Rect inset(float horizontal, float vertical) const;
    Rect anchor(Vec2 fraction, Vec2 size, Vec2 offset = Vec2(0)) const;
    Rect column(int index, int count, float gap = 0) const;
    Rect row(int index, int count, float gap = 0) const;
};

struct Transform {
    Vec3 position{0}, rotation{0}, scale{1}; // degrees
    Mat4 matrix() const;
};
struct Sprite {
    std::string texture;
    Vec2 size{64,64}, anchor{.5f,.5f};
    Color color{1};
    int layer = 0, columns = 1, rows = 1, frames = 1, frame = 0, first = 0;
    float fps = 0, time = 0;
    bool loop = true, flipX = false, flipY = false;
    float flash = 0;  // mix tinted RGB towards white, retaining texture and tint alpha
};
// Overrides for one named glTF material. Empty map paths retain the source
// textures. Tint is sRGB, additive emission is linear HDR radiance.
struct Material3D {
    std::string albedo, normal, orm, emissionMap;
    std::string clearcoatMap, clearcoatRoughnessMap, clearcoatNormal, anisotropyMap;
    std::string sheenColorMap, sheenRoughnessMap;
    std::string refractionMap;
    Color color{1};
    Vec3 emission{0};
    Vec2 uvScale{1}, uvOffset{0}, scroll{0};
    float metallic=-1, roughness=-1, normalScale=-1, occlusion=-1;
    // D3D12. -1 inherits the glTF factor. Rotation adds radians in tangent space.
    float clearcoat = -1, clearcoatRoughness = -1, clearcoatNormalScale = -1;
    float anisotropy = -1, anisotropyRotation = 0, ior = -1;
    Vec3 sheenColor{-1};       // linear RGB, multiplied by the sRGB map
    float sheenRoughness = -1; // the roughness texture uses alpha
    // Optical transmission. Positive thickness marks a closed volume. DXR
    // measures the actual path in world units. Zero distance clears absorption.
    float refraction = -1, thickness = -1, attenuationDistance = -1;
    Vec3 attenuationColor{-1};        // linear RGB at attenuationDistance
    float sway = 0, transmission = 0; // thin diffuse backlighting for foliage and cloth
    float mirror=0; // replace this fraction of specular environment light with the live mirror
    bool pin=false; // wind weight from TEXCOORD_0.y, 0 fixed, 1 free
    bool visible = true; // omit this slot from all draw and shadow passes
    // D3D12 illustrative lighting. A named mode selects a light response,
    // never a character or a mesh name. Line widths are in 1080p pixels.
    std::string shading = "pbr", shadeMap, matcapMap, shadeRamp;
    Color shadeColor{.72f, .68f, .85f, 1}, inkColor{.15f, .11f, .22f, .85f};
    float shadeThreshold = -.05f, shadeSoftness = .08f;
    float rimLight = .2f, highlight = .25f, inkWidth = 0, matcapStrength = 1;
    float shadowStart = 0; // skip nearby occluders along a sun ray, in metres
    // Provenance of this resolved value. Snapshots remain self-contained.
    std::string sourceFile;
    std::array<const std::string*, 14> textures() const {
        return {
            &albedo,          &normal,        &orm,           &emissionMap,   &clearcoatMap,     &clearcoatRoughnessMap,
            &clearcoatNormal, &anisotropyMap, &refractionMap, &sheenColorMap, &sheenRoughnessMap,
            &shadeMap,        &matcapMap,     &shadeRamp};
    }
    bool operator==(const Material3D&) const = default;
};
// Soft occlusion of indirect light. Endpoints follow an optional animated node
// or the mesh origin. Offsets are in those local frames, radius in model units.
struct Occluder3D {
    Vec3 a{0}, b{0};
    float radius=.15f, strength=.8f;
    std::string nodeA, nodeB;
};
// Ordered overlays above the primary cross-fade. A root selects that node and
// all descendants (empty = entire model). Exclusions cut off entire branches.
struct AnimationLayer3D {
    static constexpr int limit = 12;
    std::string animation, root;
    std::vector<std::string> exclude;
    float time=0, speed=1, weight=1;
    bool loop=true;
    bool modelSpaceRotation=false; // compensate the parent's rotation at the mask root
    bool additive=false; // local change from bind pose or a named reference pose
    std::string reference;
    float referenceTime=0;
    bool operator==(const AnimationLayer3D&) const = default;
    void validate() const;
};
// Applied in order after all clips. For aim and reach, target and any
// elbow/knee hints are model-space points. For rotate, target is a model-
// space rotation vector: direction is the axis, length is the angle in degrees.
struct PoseConstraint3D {
    std::string type="aim", node;
    Vec3 target{0};
    float weight=1;
    Vec3 axis{0,0,1}; // aim: local forward direction
    float limit = 180; // maximum aim or rotate correction in degrees
    // reach: solve two limb segments without stretching
    std::optional<Vec3> pole;
    float softness=0; // begin easing this many units before full extension
    bool preserveRotation=true;
    Vec3 offset{0}; // end-local contact point, requires preserveRotation
    // Optional pair for helper/twist nodes between pivots. Both must be
    // ancestors in root -> joint -> node order. Empty uses the two parents.
    std::string root, joint;
    void validate() const;
    bool operator==(const PoseConstraint3D&) const = default;
};
// A named glTF morph target on a mesh node. Values may be negative.
// "#0", "#1", ... address zero-based GLB node / target indices explicitly.
struct MorphWeight3D {
    std::string node, target;
    float weight=0;
    bool operator==(const MorphWeight3D&) const = default;
    void validate() const;
};
namespace animation {
struct GraphState;
struct SpringPose;
struct SpringSlots;
struct InertiaPose;
class Sockets;
}
namespace cloth {
class Instance;
}
// Dynamic textile on a static glTF surface. Rest positions and pin directions
// are model local. Simulation, wind and capsule radii use world metres.
struct Cloth3D {
    struct Capsule {
        Vec3 a{}, b{};
        std::string nodeA, nodeB; // optional joints on the parent
        float radius = .1f;
    };
    std::string pin = "top";
    std::string proxy; // optional low-resolution glTF simulation surface in the same model space
    float follow = 0;  // fraction of the anchor motion carried by the simulation frame
    float band = .01f, density = .18f, stretch = .0001f, bend = 800.f;
    float damping = .45f, drag = 1.2f, windScale = 1, gust = .35f, gravity = 1;
    Vec3 wind{0};
    int substeps = 4, iterations = 3;
    float teleport = 2.5f, thickness = .008f, friction = .35f;
    std::optional<float> floor;
    std::vector<Capsule> capsules;
    // Each group fits one convex collider to the corresponding skinned
    // regions of the parent. The first joint supplies the moving basis.
    std::vector<std::vector<std::string>> hulls;
    uint16_t worldMask = 0; // opt in to one-way collisions with solid body3d categories
    float strainLimit = 0;  // optional post-contact stretch ratio above rest (0 disables)
    void validate() const;
};
// Named glTF subtrees. The closest rule wins, "*" changes the default
// and "#N" addresses an exact node index. Entity copies share the rules.
class NodeRules3D {
  public:
    using Values = std::map<std::string, bool>;
    NodeRules3D() = default;
    NodeRules3D(Values values);
    NodeRules3D(std::initializer_list<Values::value_type> values);
    bool empty() const { return !data_; }
    const Values& values() const;
    void validate(const std::string& model, const std::string& lodModel) const;

  private:
    std::shared_ptr<const Values> data_;
};
struct Mesh {
    std::string model, texture, animation;
    Color color{1};
    float metallic = -1, roughness = -1, emissive = 0, time = 0, speed = 1;
    bool castShadow = true, receiveShadow = true, loop = true, unlit = false, doubleSided = false;
    // Independently sampled target pose. A nonzero fade duration advances the
    // weight automatically. With a zero duration the caller owns the weight.
    std::string blendAnimation;
    float blendTime = 0, blendSpeed = 1, blendWeight = 0, fadeSeconds = 0;
    bool blendLoop = true;
    // Optional lower-detail asset and world-space distance cuts. Zero disables a cut.
    std::string lodModel;
    float lodDistance = 0, cullDistance = 0;
    float fadeDistance = 0; // fade width before LOD and distance cuts, zero for hard cuts
    std::map<std::string,Material3D> materials; // exact name wins, "*" applies to all remaining slots
    std::vector<Occluder3D> occluders;
    // World-space eye distance for full coverage. Hidden inside half that
    // distance. Only affects the main view. Zero disables proximity fading.
    float nearFade = 0;
    // Positive local height measures to the entire actor axis, keeping
    // clothing, face and eyes on the same coverage mask.
    float nearFadeHeight = 0;
    // Optional animated midpoint of the fade axis, e.g. a seated pelvis.
    // The axis follows the actor's up direction, independent of bone roll.
    std::string nearFadeNode;
    // Allow the camera to fade only the foreground blocking its subject.
    bool cutaway = false;
    std::vector<AnimationLayer3D> layers;
    std::vector<PoseConstraint3D> constraints;
    std::vector<MorphWeight3D> morphs;
    // Runtime-only, copy-on-write playback. Cleared by play/crossFade and independent players.
    std::shared_ptr<animation::GraphState> graph;
    NodeRules3D nodes; // geometry only, animation and sockets retain the whole rig
    // Optional .instances stream. One shared, rigid mesh, local placements and sRGB tints.
    std::string instances;
    std::shared_ptr<const Cloth3D> cloth;
    std::shared_ptr<cloth::Instance> deformation; // runtime only
    uint16_t decalMask = 1;                       // receive matching projected materials, 0 disables
    std::shared_ptr<const animation::SpringPose> springs; // per-actor secondary motion, runtime only
    std::shared_ptr<const animation::SpringSlots> springSlots; // optional in-memory bookmarks
    std::shared_ptr<const animation::InertiaPose> inertia; // post-layer rotations, runtime only
    // Overrides are applied after clips and layers. Clear one with std::nullopt.
    void morph3D(std::string_view node, std::string_view target, std::optional<float> weight);
    void play(std::string clip, bool repeat = true, float rate = 1);
    void crossFade(std::string clip, float seconds, bool repeat = true, float rate = 1);
    void advance(float seconds);
};
// Procedural billboards in the local coordinate system of one entity.
// The native renderer evaluates births directly from worldTime. There is
// no per-particle state to serialize, re-simulate or send to the GPU.
struct ParticleField3D {
    std::string texture;
    Vec3 box{0}, velocity{0}, variation{0}, acceleration{0}, sway{0};
    Color color{1}, endColor{1, 1, 1, 0};
    double start = 0;
    float rate = 0, duration = 0, life = 1, lifeSpread = 0;
    float speed = 0, drag = 0, frequency = 1;
    float size = .1f, endSize = .1f, sizeSpread = 0;
    float rotation = 0, spin = 0, stretch = 0, glow = 0;
    float fadeIn = 0, fadeOut = 0, softDistance = 0, frameRate = 0;
    int columns = 1, rows = 1, frames = 0, seed = 0, burst = 0;
    bool prewarm = false, randomRotation = false;
};
using ParticleFields3D = std::vector<std::pair<std::string, ParticleField3D>>;
// Project through a unit box along local -Z. Scale the entity to set
// the width, height and depth. Higher priority layers are painted last.
struct Decal3D {
    std::string texture, normalMap, orm;
    Color color{1};
    float paint = 1, normalScale = 1, emissive = 0;
    float metallic = -1, roughness = -1; // inherit when there is no ORM map
    float angle = 80, fade = .1f;        // incidence limit in degrees, depth feather per side
    uint16_t mask = 1;
    int priority = 0;
    std::array<const std::string*, 3> textures() const { return {&texture, &normalMap, &orm}; }
};
struct Light3D {
    Color color{1};
    // Inverse-square falloff with a smooth cutoff. Cone half-angle in degrees,
    // zero for an omnidirectional light. A spot shines down local -Z.
    float intensity = 10, range = 8, cone = 0, softness = .3f;
    // Omnidirectional shadows require native GL 4.3 or D3D12. Only spots
    // project a cookie, with RGB as a color filter and alpha for opacity.
    bool shadows = false;
    std::string cookie;
    int priority = 0; // greater values retain details first under saturation
    float scatter = 0; // single scattering strength per meter, zero skips the volume
    float sourceRadius = 0; // DXR shadow emitter radius in metres. Zero uses environment shadow softness.
};
// Baked, oriented box volume. Its entity is the capture centre. The two
// best matching volumes per primitive blend into the distant environment.
struct Probe3D {
    std::string map;
    Vec3 size{10};
    float intensity=1, fade=1;
    bool projected=true;
    int priority=0;
};
struct Reverb {
    float gain = 0;         // Wet return, 0..1. Zero disables processing.
    float decay = 3.2f;     // Low-frequency decay to -60 dB, 0.2..6 s.
    float hfRatio = .42f;   // High-frequency fraction of decay, 0.1..1.
    float preDelay = .019f; // Seconds before diffusion, 0..0.12.
    bool operator==(const Reverb&) const = default;
};
// A positional loop at the entity's world origin. Child entities follow
// their parent. A zero mask skips occlusion, a zero radius uses one ray.
struct Emitter3D {
    std::string file;
    float gain=.35f, range=18, rate=1, send=.25f, radius=.22f;
    int priority=0;
    uint16_t mask=0xffff;
    bool enabled=true;
};
// An oriented box in local space. Fade is measured inward from each face.
struct AcousticZone {
    Vec3 size{10};
    float fade=1, dry=1;
    int priority=0;
    bool enabled=true;
    Reverb reverb{.55f};
};
struct Body2D {
    std::string type = "static", shape = "box";
    Vec2 size{32,32}, offset{0}, velocity{0};
    float gravityScale = 1, restitution = 0, friction = .2f, density = 1;
    bool sensor = false, lockRotation = true;
};
struct Body3D {
    std::string type = "static", shape = "box";
    Vec3 size{1}, offset{0}, velocity{0};
    float restitution = 0, friction = .2f, density = 1;
    bool sensor = false, lockRotation = true, gravity = true;
    uint16_t category = 1, mask = 0xffff; // Both bodies must accept the other's category.
    Vec3 localOffset{0}; // metres in body axes, independent of mesh scale
    // Static "mesh" uses the entity's scale and the model's own dimensions.
    // Leave this empty to use mesh.model, or specify a simplified proxy.
    std::string model;
    NodeRules3D nodes; // mesh shape only, inherits mesh.nodes when both model and nodes are empty
    Vec3 angularVelocity{0}; // world axes, degrees per second
    float linearDamping = 0, angularDamping = 0;
    Vec3 displacement(Vec3 rotation) const;
};
// The world anchor and axis describe the frame at the time of attachment.
// Motor or limit changes do not reset it. Hinge angles use degrees.
struct Joint3D {
    struct Motor {
        float speed{}, maxForce{};
        bool operator==(const Motor&) const = default;
    };
    std::string type = "fixed", a, b;
    Vec3 anchor{0}, axis{0, 1, 0};
    std::optional<Vec2> limits;
    std::optional<Motor> motor;
    bool collide = false, enabled = true;
    float breakForce = 0, breakTorque = 0;
    struct State {
        bool active = false, broken = false;
        Vec3 force{0}, torque{0};
        Vec3 worldAnchor{0}, worldAnchorB{0}, worldAxis{0};
        float angle = 0, translation = 0;
        uint64_t instance = 0;
    } state; // read-only solver output, ignored on assignment
    bool sameFrame(const Joint3D& rhs) const;
    static Joint3D fromJson(const Json& value);
    Json toJson(bool withState = false) const;
};
struct Entity : Transform {
    std::string id, parent;
    // Empty inherits the entity transform. Otherwise inherit a glTF node
    // in the parent's primary mesh, by unique name or #index.
    std::string parentNode;
    bool visible = true;
    Json properties = Json::object();
    std::optional<Sprite> sprite;
    std::optional<Mesh> mesh;
    std::optional<Body2D> body2d;
    std::optional<Body3D> body3d;
    std::optional<Light3D> light;
    std::optional<Decal3D> decal;
    ParticleFields3D particles3d;
    std::optional<Probe3D> probe;
    uint64_t instance = 0; // assigned by World, read-only and not serialized
    // Optional lifetime dependency for runtime-created independent roots,
    // e.g. skeletal rigid bodies. Does not inherit a transform.
    uint64_t ownerInstance = 0;
};
struct Camera2D {
    Vec2 center{640,360};
    float zoom = 1;
};
// Display-only orbit input for a Y-up camera with a locked pointer. The game
// still consumes the full delta once per tick and owns the solved camera.
struct PointerOrbit3D {
    Vec3 pivot{0};
    Vec2 sensitivity{0}; // signed degrees per pixel, yaw (+Z toward +X) and elevation
    Vec2 pitch{-89,89};
    float radius = .18f;
    uint16_t mask = 0xffff;
    std::string ignore;
    uint64_t lastMotion{}; // last tick that folded mouse movement into the view
};
// Vertical segment at the subject in world space. Camera rays through
// its silhouette may remove foreground coverage on opted-in meshes.
struct Cutaway3D {
    Vec3 center{};
    float height = 0, radius = .4f, feather = .24f;
};
struct Camera3D {
    Vec3 eye{0,4,8}, target{0,1,0}, up{0,1,0};
    float fov = 55, height = 12, nearPlane = .1f, farPlane = 150;
    bool ortho = false;
    // Axial focus distance in metres (0 follows target). Entrance pupil
    // diameter in millimetres. Pinhole and orthographic views stay sharp.
    float focus = 0, aperture = 0;
    float shutter = 0; // exposure angle in degrees at 60 Hz. D3D12, opaque and masked surfaces.
    float focusRadius = 0; // D3D12 half-width in metres of an artistic in-focus interval.
    uint32_t shot = 0; // Render history continuity only. Not stored in scene files.
    std::optional<PointerOrbit3D> pointer; // runtime only, opt in on each camera write
    std::optional<Cutaway3D> cutaway;      // likewise, independent of pointer control
    float focusDistance() const { return focus>0 ? focus : glm::distance(eye,target); }
    float planeDepth(Vec3 point) const { return glm::dot(point-eye,glm::normalize(target-eye)); }
    Mat4 matrix(float aspect) const;
};
// An Earth-like atmosphere. One world metre spans scale optical metres.
// Solar colour and intensity describe the light above the atmosphere.
struct Atmosphere3D {
    float seaLevel = 0, scale = 1;
    float rayleigh = 1, mie = 1, ozone = 1, anisotropy = .8f;
    float multipleScattering = 1, skyLight = 1;
    void validate() const;
};

// Automatic metering operates in linear scene light, before exposure compensation.
struct AutoExposure {
    float minEV = -4, maxEV = 4;
    float low = .1f, high = .9f;       // retained quantile interval
    float center = .6f;                // 0 uniform, 1 strongly centre-weighted
    float toLight = .2f, toDark = .8f; // half-life in seconds
    void validate() const;
};

// World-space positions are first + spacing * integer grid coordinates.
struct DiffuseGI {
    Vec3 first{0};
    std::array<uint32_t, 3> grid{1, 1, 1};
    Vec3 spacing{1};
    float response = .18f; // seconds for a stable light estimate to forget 90% of its past
    std::string scroll = "fixed"; // center selected axes (xz or xyz) on the camera target in whole cells
    int period = 1;               // refresh retained samples in this many renders, new samples immediately
    static constexpr uint32_t limit = 8192;
    size_t samples() const;
};
// World-space region receiving light concentrated by refractive casters.
struct Caustics3D {
    Vec3 center{0};
    float radius = 2;
    int resolution = 256;
    float blend = 1;
    void validate() const;
};
struct Environment {
    Color sky = hex("#73abe1"), horizon = hex("#fff3de"), ground = hex("#afbad2");
    Color sun = hex("#fff1d6"), ambient = hex("#b6cae5");
    Vec3 direction{-.5f,.85f,.45f};
    float intensity = 2.2f, fogStart = 28, fogEnd = 85, shadowSize = 34;
    bool shadows = true;
    bool shadowCache = true; // reuse unchanged native depth layers or update bounded regions
    int shadowCascades = 1;
    int pointShadowLimit = 4; // 0..8 point lights, six 512 px faces each
    float shadowSoftness = 0; // 0: fixed PCF, 0..1: blocker-dependent penumbra
    // Exposure in stops. Bloom threshold is measured in exposed linear light.
    float exposure = 0, bloom = .10f, bloomThreshold = 1, vignette = .08f, saturation = 1;
    bool filmic = false;
    float warmth = 0, tint = 0, contrast = 1;
    std::string look; // compiled .look volume, scene-linear or display sRGB
    float lookStrength = 1;
    float ambientOcclusion = .55f, occlusionRadius = .65f;
    bool horizonOcclusion = false; // native depth and normal prepass, for indirect light only
    bool adaptiveRays = false; // D3D12 coherent soft shadows and resolution-aware AO and volume sampling
    // Native screen-space reflection of opaque surfaces. At zero no
    // extra render attachments or tracing work are requested.
    float reflections = 0, reflectionDistance = 35, reflectionThickness = .15f, reflectionRoughness = .56f;
    bool fxaa = true;
    // Native temporal reconstruction during continuous play. The portable
    // sample count and FXAA remain the fallback for single-frame views.
    bool temporalAA = false;
    bool occlusionCulling = true; // D3D12 may use current-frame depth to reject large batches.
    float temporalSharpness = .18f;
    float renderScale = 1; // D3D12 scene resolution relative to the output. The canvas stays at display size.
    float clusterPixels = 1; // projected error target for static cluster hierarchies. Zero forces the full mesh.
    int samples = 1; // requested on the 3D color/depth pass: 1, 2 or 4
    float clouds = 0, cloudScale = 1, cloudSpeed = 1, stars = 0, shafts = 0;
    // Native illustrated cumulus. Shade is an sRGB sky-fill tint.
    float cloudBands = 0;
    float rampPhase = 0; // first to last row of illustrated material ramps
    Color cloudShade{.64f, .76f, .96f, 1};
    float haze = 0, sunSize = 1;
    // Extinction per metre at mistHeight, halved for every mistHalfHeight above.
    Color mistColor = hex("#a8b6cf");
    float mistDensity=0, mistHeight=0, mistHalfHeight=6, mistSun=.12f;
    float moon = 0, nebula = 0, aurora = 0;
    Vec2 wind{1,0}; // horizontal gusts, world X/Z
    float windGust = 0; // 0..1 spatial variation, zero retains a steady wind
    Vec3 windAt(Vec2 xz, double worldTime) const;
    std::string ibl; // prefiltered panorama, optional
    float iblIntensity=1, iblRotation=0, iblBackground=0;
    // A shared planar reflection for designated material slots. Zero scale disables it.
    Vec3 mirrorPoint{0}, mirrorNormal{0,1,0};
    float mirrorScale=0;
    // Native diffuse lighting sampled in world space. Bias is in fractions of a grid interval.
    std::string irradiance;
    float irradianceIntensity = 1, irradianceBlend = 1, irradianceBias = .06f;
    std::optional<DiffuseGI> diffuseGI;
    std::optional<Caustics3D> caustics;
    std::optional<AutoExposure> autoExposure;
    std::optional<Atmosphere3D> atmosphere;
};
struct WaterSample {
    float height=0, verticalSpeed=0;
    Vec3 normal{0,1,0};
    unsigned pool = 0; // one-based index, zero for the open sea
};
struct WaterPool {
    Vec3 center{};
    Vec2 radii{1};
    float waveHeight = .008f, waveScale = .28f, clarity = .34f, foamWidth = .042f;
};
struct WaterRipple {
    Vec2 center{};
    double start{};
    float amplitude{}, speed{};
    unsigned pool{};
    static constexpr float lifetime = 1.6f;
};
struct Ocean {
    Color deep = hex("#0d526b"), shallow = hex("#22bfb9"), foam = hex("#dff9ff");
    float height = 0, waveHeight = .24f, waveScale = 1, speed = 1;
    float clarity = 5, foamWidth = 1.4f, reflection = 1;
    float waveBands = 0; // graphic crests, broken specular lines and shallow patches
    static constexpr size_t maxPools = 8, maxRipples = 12;
    std::vector<WaterPool> pools;
    std::vector<WaterRipple> ripples; // runtime only
    unsigned poolAt(Vec2 xz) const;
    void ripple(Vec2 xz, double worldTime, float amplitude=.018f, float speed=1.4f);
    // Camera-independent mean surface over a Gaussian footprint in world metres.
    // Radius zero follows the displaced vertices in the near field.
    WaterSample sample(Vec2 xz, double worldTime, float radius=0) const;
};

// A bounded trail of local influences, sampled in world space. The same
// positions drive rasterized vegetation, ray geometry and motion vectors.
struct FoliageTrail {
    static constexpr size_t capacity = 8;
    struct Touch {
        Vec3 feet{}, origin{};
        Vec2 velocity{};
        float radius{}, push{};
        double start{};
    };
    std::array<Touch,capacity> touches{};
    size_t count{};
    void brush(Vec3 feet, Vec3 velocity, double time, float radius=.84f, float push=.42f);
    size_t sample(double time, std::array<Vec4,capacity*2>& output) const;
    // One instanced point after contact and sway. Supply the world-space
    // placement origin, resting point and sway after the material's pin mask.
    Vec3 point(const Environment&, Vec3 root, Vec3 rest, double time, float sway) const;
};

struct CollisionMesh3D;
struct Solver3D {
    uint16_t velocityIterations = 6, positionIterations = 3;
    uint16_t substeps = 1; // 1..8 rigid-body solves per fixed tick
};
namespace scene {
class MaterialLibrary;
}
class World {
public:
    std::string name;
    Camera2D camera2d;
    Camera3D camera3d;
    Environment environment;
    std::optional<Ocean> ocean;
    FoliageTrail foliage; // runtime only
    Vec2 gravity2d{0};
    Vec3 gravity3d{0,-9.81f,0};
    Solver3D solver3d;
    Json properties = Json::object(), prefabs = Json::object();
    // Stable references until that entity is destroyed or the scene is replaced.
    Entity& get(const std::string& id);
    const Entity& get(const std::string& id) const;
    Entity* find(const std::string& id);
    Entity& create(std::string id, std::string prefab = {});
    // A sparse change applies to this instance only. Children use root/name ids.
    Entity& create(std::string id, const std::string& prefab, const Json& changes);
    void destroy(const std::string& id); // includes descendants
    const std::map<std::string,Entity>& entities() const { return objects_; }
    // Sparse, keyed by entity ID. Pass std::nullopt to remove a component.
    static constexpr size_t maxEmitters3D=256, maxAcousticZones=64;
    const auto& emitters3D() const { return emitters_; }
    const auto& acousticZones() const { return zones_; }
    void setEmitter3D(const std::string& id,std::optional<Emitter3D> value);
    void setAcousticZone(const std::string& id,std::optional<AcousticZone> value);
    // Accumulate world-space loads for the next simulated tick. Omit the
    // application point to act through the center of mass. SI units.
    void force3D(const std::string& id, Vec3 newtons, std::optional<Vec3> point = {});
    void impulse3D(const std::string& id, Vec3 impulse, std::optional<Vec3> point = {});
    void torque3D(const std::string& id, Vec3 torque);
    void angularImpulse3D(const std::string& id, Vec3 impulse);
    const auto& joints3D() const { return joints_; }
    void setJoint3D(const std::string& id, std::optional<Joint3D> joint);
    // Procedural colliders use a scene-local @name, file-backed ones load on demand.
    void defineCollisionMesh(std::string name, CollisionMesh3D geometry);
    const std::shared_ptr<const CollisionMesh3D>& collisionMesh(const Entity& entity) const;
    Mat4 matrix(const std::string& id) const;
    // Omit local to keep the world transform. Supply Transform{} to snap.
    void attach3D(const std::string& id, std::string parent, std::string node, std::optional<Transform> local = {});
    void detach3D(const std::string& id);
    Vec3 localPoint(const std::string& id,Vec3 worldPoint) const;
    Vec3 worldPoint(const std::string& id,Vec3 localPoint) const;
    void validate() const;
    using DocumentLoader = std::function<Json(const std::string&)>;
    static World fromJson(const Json& description, const DocumentLoader& readAsset = {});
    Json toJson() const;
private:
    friend class Physics;
    friend class Runtime;
    friend class CellStream;
    std::weak_ptr<class Assets> media_;
    std::weak_ptr<animation::Sockets> sockets_;
    Mat4 spatial(const Entity& object, bool unmounted) const;
    Mat4 nodeFrame(const Entity& object, const Entity& owner) const;
    using MeshVariants = std::map<NodeRules3D::Values, std::shared_ptr<const CollisionMesh3D>>;
    mutable std::map<std::string, MeshVariants> collisionMeshes_;
    std::pair<bool, bool> validatePhysics(bool mount = false) const;
    uint64_t nextInstance_ = 1;
    std::map<std::string,Entity> objects_;
    std::map<std::string,Emitter3D> emitters_;
    std::map<std::string,AcousticZone> zones_;
    struct Load3D {
        uint64_t instance{};
        Vec3 force{0}, torque{0};
        Vec3 impulse{0}, angularImpulse{0}; // force equivalents over one tick
    };
    std::map<std::string, Load3D> loads_;
    std::map<std::string, Joint3D> joints_;
    void loadJoints(const Json& source);
    void validateJoint(const std::string& id, const Joint3D& joint) const;
    void accumulate3D(const std::string& id, Vec3 force, Vec3 torque, std::optional<Vec3> point, bool impulse = false);
    void loadAcoustics(const std::string& id,const Json& source);
    Entity& spawnPrefab(const std::string& id, const std::string& prefab, const Json& changes, bool validateNow,
                        scene::MaterialLibrary&);
    void validateEntity(const std::string& id, const Entity& entity) const;
};

struct Action {
    bool held{}, pressed{}, released{}, cancelled{};
};
struct Gamepad {
    bool connected{};
    Vec2 left{0}, right{0}; // unit disks, positive right and down
    float lt{}, rt{};      // triggers in [0,1]
    bool operator==(const Gamepad&) const = default;
    Json toJson() const;
private:
    friend class Gamepads;
    uint32_t buttons_{};
};
class Input {
public:
    // Players 1..4. Buttons use held/pressed/released/action like keyboard
    // keys, e.g. PAD:A, PAD:RT, PAD2:START. Unplugged pads read as zero.
    static constexpr unsigned maxGamepads=4;
    const Gamepad& gamepad(unsigned player=1) const;
    // Union of key names, PAD:button and MOUSE:button bindings. Transitions are for
    // the logical action (first down, last up), including sub-tick taps.
    Action action(const std::vector<std::string>& bindings, bool cancel = false) const;
    bool cancelled() const { return cancelled_; }
    bool held(std::string_view key) const;
    bool pressed(std::string_view key) const;
    bool released(std::string_view key) const;
    bool mouseHeld(std::string_view button = "LEFT") const;
    bool mousePressed(std::string_view button = "LEFT") const;
    // Ordered down edges in logical pixels, including presses released before
    // this tick. Read during update. Do not retain the reference across ticks.
    struct MousePress {
        std::string button;
        Vec2 position;
    };
    const std::vector<MousePress>& mousePresses() const { return presses_; }
    // Any down edge within bounds since the previous tick. mouse remains the latest position.
    bool mousePressedIn(Rect bounds, std::string_view button = "LEFT") const;
    bool mouseReleased(std::string_view button = "LEFT") const;
    Vec2 drag(std::string_view button = "LEFT") const;
    Json toJson() const;
    Vec2 mouse{0}, delta{0};
    float wheel = 0;
    void key(std::string_view name, bool down);
    // A stable ID per physical source of the same logical key. ID 0 is for key()/replays.
    void physicalKey(std::string_view name, int source, bool down);
    void button(std::string_view name, bool down);
    void move(Vec2 point);
    void scroll(float distance);
    void endFrame();
    void clear();
private:
    friend class Runtime;
    friend class Gamepads;
    friend class InputTrack;
    struct Recording* recording_ = nullptr;
    std::array<Gamepad,maxGamepads> pads_{};
    void changeKey(std::string_view name,int source,bool down,bool record);
    struct Key { bool held{}, pressed{}, released{}; Vec2 motion{0}; };
    using Keys = std::map<std::string,Key,std::less<>>;
    Keys keys_, buttons_;
    std::map<std::string,std::set<int>,std::less<>> sources_;
    std::vector<MousePress> presses_;
    struct Edge { std::string name; bool down; };
    std::vector<Edge> edges_;
    bool cancelled_{};
    static Key read(const Keys&, std::string_view);
    static void set(Keys&, std::string_view, bool);
};

enum class Align { Left, Center, Right };
struct Light2D {
    Vec2 center{0}, radius{1};  // logical screen pixels
    Color color{1};
    float strength=1;
};
class UI {
public:
    // All drawing uses screen pixels, in submission order. Text y is the line top.
    // Rotation in degrees around center. uv is normalized {x,y,w,h}.
    void image(const std::string& texture, Rect bounds, Color tint = Color(1),
               float rotation = 0, Rect uv = {0,0,1,1}, float flash = 0);
    void sprite(const std::string& texture, Rect bounds, int frame, int columns, int rows,
                bool flipX = false, Color tint = Color(1), float rotation = 0, bool flipY = false,
                float flash = 0);
    void rect(Rect bounds, Color tint, float radius = 0);
    void gradient(Rect bounds, Color from, Color to, bool horizontal = false, float radius = 0);
    void line(Vec2 from, Vec2 to, float thickness, Color tint);
    // Clockwise degrees, starting at +X. A negative sweep goes counterclockwise.
    void arc(Vec2 center, float radius, float start, float sweep, float thickness, Color tint);
    void glow(Rect bounds, Color tint); // soft ellipse, straight alpha
    // Attenuate previously drawn RGB, preserving alpha and later commands.
    // The ambient alpha controls the effect. Up to 12 lights per pass.
    static constexpr int maxLights=12;
    void light2D(Color ambient, const std::vector<Light2D>& lights);
    void text(const std::string& utf8, Vec2 position, float size, Color tint = Color(1),
              Align align = Align::Left, float tracking = 0);
    void bar(Rect bounds, float ratio, Color fill, Color track = Color(0,0,0,.6f), float radius = 0);
    void button(Rect bounds, const std::string& label, float size, bool hover,
                Color fill, Color ink = Color(1), float radius = 8);
    struct Command {
        enum Kind { Image, Text, Box, Lighting, Gradient, Stroke } kind;
        std::string content;
        Rect bounds, uv;
        Color tint;
        float value;
        Align align{};
        int columns = 1, rows = 1;
        float flash = 0;
        size_t firstLight{}, lightCount{};
        Color endTint{1};
        float rotation=0, tracking=0;
        bool horizontal=false;
    };
    const std::vector<Command>& commands() const { return commands_; }
    const Light2D& light(size_t offset) const { return lights_.at(offset); }
    void clear() { commands_.clear(); lights_.clear(); }
private:
    std::vector<Command> commands_;
    std::vector<Light2D> lights_;
};

struct Particle {
    Vec3 position{0}, velocity{0}, acceleration{0};
    Color color{1}, endColor{1,1,1,0};
    float size = 8, endSize = 0, life = 1, age = 0, rotation = 0, spin = 0;
    bool in3D = false; // world units in 3D, world pixels otherwise
    std::string texture; // empty uses a soft disc
    float glow = 0; // >0 for an additive HDR billboard in a 3D scene
    float stretch = 0; // seconds of projected velocity to add along a glowing particle
    float drag = 0; // exponential loss of velocity per second
    // Optional instanced 3D mesh, scaled by size and animated without an
    // entity or a rigid body. Local Euler degrees and degrees per second.
    std::string model;
    Vec3 aspect{1}, angles{0}, angularVelocity{0};
    // Native HDR billboards. A positive distance softens intersections in
    // metres. A zero frame rate plays the sheet once over the lifetime.
    float softDistance = 0, frameRate = 0;
    int columns = 1, rows = 1, frames = 0;
    void advance(float seconds);
    // Kept with the particle when compacting the pool. Prevent a fixed
    // animation boundary from drifting by a tick after many additions.
    float ageRemainder = 0;
};
struct TrailSample {
    Vec3 point;
    Color color;
    float width, life, glow, age{};
    // A second edge fixes the strip in world space instead of facing the eye.
    std::optional<Vec3> base;
    Color baseColor{1};
};
struct Contact {
    std::string a, b;
    bool sensor = false, spatial = false, began = false;
    uint32_t points{};
    Vec3 point{0}, normal{0}; // deepest contact, world-space normal from a to b
    float depth{}, closingSpeed{}, slidingSpeed{};
    Json toJson() const;
};
// Layer names outlive a streamed-out collider. Weights use the authored
// macro mask so gameplay is independent of mips and micro-height shading.
struct SurfaceMix3D {
    std::shared_ptr<const std::vector<std::string>> names;
    Vec4 weights{0};
    explicit operator bool() const { return names && !names->empty(); }
    std::string_view dominant() const {
        if (!*this)
            return {};
        int best = 0;
        for (int i = 1; i < 4 && i < int(names->size()); ++i)
            if (weights[i] > weights[best])
                best = i;
        return names->at(best);
    }
    float weight(std::string_view layer) const {
        if (*this)
            for (int i = 0; i < 4 && i < int(names->size()); ++i)
                if (names->at(i) == layer)
                    return weights[i];
        return 0;
    }
};
struct Hit {
    std::string id;
    Vec3 point{0}, normal{0};
    float distance = 0;
    int triangle = -1;
    std::string material;
    SurfaceMix3D surface;
};
struct Event { std::string type; Json data; };
struct ScreenRegion {
    Rect bounds;
    int layer{};
    int order{};
};

enum class AudioBus { Effects, Music, Dialogue, UI };
struct AudioMix {
    AudioBus bus = AudioBus::Effects;
    float send = 0;      // Post-fader send to the shared room, 0..1.
    float occlusion = 0; // 0..1, softens and darkens the direct path.
    float dry = 1;       // Direct path only. The room still receives the full send.
    // Optional point source in listener coordinates (+X right, +Y up, -Z forward).
    // A missing direction preserves stereo. The camera helpers supply it automatically.
    std::optional<Vec3> direction{};
    bool operator==(const AudioMix&) const = default;
};

class Audio {
public:
    virtual ~Audio() = default;
    // Request a clip before a transition. Does not create a playing voice.
    virtual void prepare(const std::string& /*file*/) {}
    // Enable binaural playback for positional audio. Returns the actual mode.
    // Calling again can prime a burst of sources during a loading screen.
    virtual bool headphones(bool /*enabled*/, unsigned /*ready*/ = 4) { return false; }
    virtual bool headphones() const { return false; }
    virtual void bus(AudioBus, float /*gain*/, float /*rampSeconds*/ = .06f) {}
    virtual void reverb(Reverb, float /*rampSeconds*/ = .18f) {}
    // Stereo balance in [-1,1]. Attenuates the opposite channel linearly
    // without mixing channels. Mono sources are copied to both channels.
    virtual void play(const std::string& file, float volume = 1, float pan = 0) = 0;
    // One-shot pitch and speed multiplier, 0.25..4. Existing backends may
    // fall back to their original playback speed.
    virtual void play(const std::string& file, float volume, float pan, float /*playbackRate*/) {
        play(file,volume,pan);
    }
    virtual void play(const std::string& file, float volume, float pan, float rate, AudioMix) {
        play(file,volume,pan,rate);
    }
    virtual void spatial(const std::string& file, Vec3 source, Vec3 listener,
                         float volume = 1, float range = 18) = 0;
    void spatialFromCamera(const std::string& file, Vec3 source, const Camera3D& listener,
                           float gain = 1, float range = 18, float rate = 1, AudioMix mix = {});
    // Updating an active slot with the same file preserves playback position.
    static constexpr unsigned maxLoops = 16;
    virtual void loop(unsigned slot, const std::string& file, float gain = 1, float pan = 0,
                      float rate = 1, float rampSeconds = .04f) = 0;
    virtual void loop(unsigned slot, const std::string& file, float gain, float pan,
                      float rate, float rampSeconds, AudioMix) {
        loop(slot,file,gain,pan,rate,rampSeconds);
    }
    virtual void stopLoop(unsigned slot, float fadeSeconds = .12f) = 0;
    void loopFromCamera(unsigned slot, const std::string& file, Vec3 source, const Camera3D& listener,
                        float gain = 1, float range = 18, float rate = 1, float rampSeconds = .04f,
                        AudioMix mix = {});
    virtual void music(const std::string& file, float volume = .5f, bool loop = true) = 0;
    virtual void stopMusic() = 0;
    // Existing custom audio backends may fall back to an immediate change.
    virtual void music(const std::string& file, float volume, bool loop, float /*fadeSeconds*/) {
        music(file,volume,loop);
    }
    virtual void music(const std::string& file, float volume, bool loop, float fadeSeconds, AudioMix) {
        music(file,volume,loop,fadeSeconds);
    }
    virtual void stopMusic(float /*fadeSeconds*/) { stopMusic(); }
    virtual void volume(float master) = 0;
};

class Collision3D;
class Context {
public:
    explicit Context(Audio& backend);
    World world;
    Input input;
    UI ui;
    Audio& audio;
    Json state = Json::object(), config = Json::object();
    int width = 1280, height = 720;
    bool pixelArt = false;
    uint64_t frame = 0;
    double time = 0;
    double worldTime = 0; // Pauses with frozen, drives water, clouds and wind.
    uint32_t seed = 1;
    bool frozen = false;
    std::vector<Contact> contacts;
    std::vector<Particle> particles;
    std::map<std::string,std::vector<TrailSample>,std::less<>> trails;
    std::vector<Event> events;

    float random(float low = 0, float high = 1);
    void reseed(uint32_t value);
    bool touching(std::string_view a, std::string_view b) const;
    std::optional<Hit> raycast(Vec3 origin, Vec3 direction, float distance,
                               const std::string& ignore = {}, uint16_t mask = 0xffff) const;
    Collision3D collision3D() const; // Include <ifscape/collision3d.hpp> for sphere/capsule queries.
    Vec3 project(Vec3 point) const; // x/y logical pixels, z in [0,1] if in front within clip
    // Animated glTF node in world space, sampled from the full-detail rig.
    // afterPhysics sees the same pose that will be rendered this tick.
    Mat4 socket(const std::string& entity, std::string_view node) const;
    Json cloth3D(const std::string& entity, std::optional<size_t> point = {}) const;
    void nodes3D(const std::string& entity, NodeRules3D rules);
    bool nodeVisible3D(const std::string& entity, std::string_view node) const;
    float morph3D(const std::string& entity, std::string_view node, std::string_view target) const;
    Vec2 screenToWorld(Vec2 point) const;
    Vec2 worldToScreen(Vec2 point) const;
    void emit(const Particle& particle);
    // Append a world-space sample each simulation tick. Expired strips are removed.
    void trail(std::string id, Vec3 point, Color color, float width, float life = .35f, float glow = 1);
    // Span two moving points, for example the grip and tip of a sword.
    void ribbon(std::string id, Vec3 base, Vec3 tip, Color baseColor, Color tipColor,
                float life = .15f, float glow = 1);
    void post(std::string type, Json data = nullptr);
    // Only the first request in each named group plays during a simulation
    // step, including afterPhysics. Ordinary audio.play is independent.
    bool playOnce(std::string group, const std::string& file, float volume = 1,
                  float pan = 0, float playbackRate = 1, AudioMix mix = {});
    // Sample solid geometry between the camera and an emitter. A zero radius
    // uses just the centre ray. Call at a chosen rate and ramp the result.
    float soundOcclusion(Vec3 source, float radius = .28f, const std::string& ignore = {},
                         uint16_t mask = 0xffff) const;
    Json acousticInfo() const; // Last completed listener update, including voice and ray budgets.
    // Optional player-view feedback bounds for objects drawn by game code.
    // Submit from start/update/afterPhysics. Regions last one simulation tick.
    void region(std::string id, Rect screenBounds, int layer = 0);
#ifndef IFSCAPE_RELEASE
    const std::map<std::string,ScreenRegion>& regions() const { return regions_; }
#endif
    Rect screen() const { return {0,0,float(width),float(height)}; }
    bool clicked(Rect bounds) const { return input.mousePressedIn(bounds); }
    // Deferred until after this tick. The next scene receives its own
    // snapshot. Reset and reload restart from that same snapshot.
    void scene(std::string path, Json arrival = Json::object());
    // Commit additive scene cells at this tick. Empty sources restore the
    // persistent follow entity or camera. Pins remain until the next call.
    void stream3D(std::vector<Vec3> sources = {}, const std::vector<std::string>& pinned = {});
    Json cells3D() const;
    const Json& arrival() const { return arrival_; }
    void reset();
    void reload();
    bool scripted() const;
    void quit();
    void log(std::string message);
    void warn(std::string message);
    Json load(const std::string& key, Json fallback = nullptr) const;
    void save(const std::string& key, const Json& value);
    Json readJson(const std::string& relativePath) const;
    Material3D loadMaterial3D(const std::string& path) const;

  private:
    uint32_t rng_ = 1;
    Json arrival_ = Json::object();
    std::set<std::string> playedThisStep_;
#ifndef IFSCAPE_RELEASE
    std::map<std::string,ScreenRegion> regions_;
#endif
    friend class Runtime;
    friend class SoundBank;
    friend class AnimationPlayer3D;
    friend class AnimationGraph3D;
    friend class MotionMatching3D;
    friend struct Reaction3D;
    friend class Ragdoll3D;
    class Runtime* runtime_ = nullptr;
    struct Session* session_ = nullptr;
};

class Game {
public:
    virtual ~Game() = default;
    virtual void start(Context& ctx) = 0;
    virtual void update(Context& ctx, float delta) = 0;
    virtual void afterPhysics(Context&, float) {}
    virtual void draw(Context&) {}
    virtual void stop(Context&) {}
};
// Define this function in the game. A new instance is created on reset or scene switch.
std::unique_ptr<Game> createGame();
} // namespace ifscape
