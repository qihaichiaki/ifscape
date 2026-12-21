#pragma once
#include "images.hpp"
#include "decals.hpp"
#include "rendering/pose_pool.hpp"
#include "rendering/presentation.hpp"
#include "rendering/placements.hpp"
#include "rendering/color_table.hpp"
#include "rendering/field_grid.hpp"

namespace ifscape::render::dx12 {
using float4x4 = Mat4;
using float3 = Vec3;
using float4 = Vec4;
using uint4 = glm::uvec4;
using uint = uint32_t;
#include "shaders/scene.hlsli"
static_assert(sizeof(DrawData) == 27 * 16 && sizeof(SceneData) == 99 * 16 && sizeof(MotionData) == 7 * 16);
static_assert(FoliageTrail::capacity == 8);
static_assert(sizeof(MeshVertex) == 96);
static_assert(sizeof(FinishData) == 12 * 16);
static_assert(sizeof(PlacementJob) == 8 && sizeof(SceneLight) == 96 && sizeof(ProbeData) == 16 * 16);
static_assert(sizeof(ClusterJob) == 16);
static_assert(Cel == 1 && Skin == 2 && Face == 3 && Hair == 4 && Eye == 5 && Foliage == 6);
inline constexpr std::array<std::string_view, 7> shadingNames{"pbr", "cel", "skin", "face", "hair", "eye", "foliage"};

struct RawBuffer {
    explicit RawBuffer(Device&, size_t size);
    Resource data;
    View view;
    size_t capacity{}, used{};
    unsigned append(Device&, const void*, size_t);
    void finish(Device&);
};
struct Section : MeshPart {
#ifdef IFSCAPE_DEV
    std::array<std::string, 12> sources;
#endif
    SurfaceMaps<Image> material;
    uint4 geometry, indexView;
    uint vertexCount{};
    uint clusterStart{}, clusterCount{}, clusterBytes{}, clusterCommands{};
    void bind(const RawBuffer&, unsigned v, unsigned i, unsigned vertices);
};
struct Model : animation::Rig {
#ifdef IFSCAPE_DEV
    std::string file;
#endif
    std::vector<Section> sections;
    std::shared_ptr<RawBuffer> page;
    Model() = default;
    Model(Assets&, Images&, const std::string&);
    void bind(const PackedGeometry&);
};
struct Instances {
    explicit Instances(Device&, std::span<const Mat4>);
    RawBuffer buffer;
    uint count;
    std::vector<Box> blocks;
    std::vector<std::array<uint8_t, 3>> pivots;
};
#ifdef IFSCAPE_DEV
struct SurfaceInfo {
    std::string_view file, material, node;
    uint nodeIndex{};
    const Section* part{};
    Json maps(const Mesh*) const;
};
#endif
struct Scene {
    Scene(Device&, Assets&, Images&);
    void preload(const std::string&);
    void prepare(const World&);
    std::vector<GpuAddress> trim(const Assets::Names&);
    void retainPrevious(const Context& c) {
        display.retainPrevious(c, [this](const std::string& path) {
            const auto it = models_.find(path);
            return it == models_.end() ? nullptr : it->second.get();
        });
    }
    void gather(const Context&, Viewport, bool adaptive = true, float fraction = -1);
    Json stats() const;
    Json inventory() const {
        return {{"modelCount", models_.size()},
                {"placementStreams", placements_.size()},
                {"geometryBytes", geometryBytes_},
                {"visibleDraws", 0}};
    }
    SceneData state{};
    Presentation display;
    Decals decals;
    std::vector<DrawData> draws;
    std::vector<FinishData> finishes;
    bool layeredOpaque{}, layeredAlpha{}, particleFields{}, linework{};
    std::vector<uint64_t> owners;
#ifdef IFSCAPE_DEV
    // Same order as draws, including the sorted transparent tail.
    std::vector<SurfaceInfo> surfaces;
#endif
    std::vector<Mat4> bones;
    std::vector<float> shapes;
    std::vector<SceneLight> lights;
    std::vector<ProbeData> probes;
    std::vector<PlacementJob> jobs;
    std::vector<ClusterJob> clusterJobs;
    uint clusterCount{}, clusterCommands{};
    float clusterPixels{};
    struct WindStream {
        uint draw;
        const Instances* instances;
    };
    std::vector<WindStream> wind;
    uint opaque{}, slots{};
    uint64_t triangleCandidates() const { return triangles_; }

  private:
    Device& d_;
    Assets& assets_;
    Images& images_;
    struct Panorama {
        explicit Panorama(Device& d) : view(d) {}
        Resource cube;
        View view;
        size_t bytes{};
        ProbeData data{};
    };
    std::map<std::string, std::shared_ptr<Panorama>, std::less<>> maps_;
    struct Look : ColorTable {
        explicit Look(Device& d) : view(d) {}
        View view;
        Resource volume;
    };
    std::map<std::string, std::shared_ptr<Look>, std::less<>> looks_;
    std::string currentLook_;
    const Look& look(const std::string&);
    struct Field {
        FieldGrid grid;
        RawBuffer data;
        Field(Device&, const FieldGrid&, std::span<const uint8_t>);
    };
    std::map<std::string, std::shared_ptr<Field>, std::less<>> fields_;
    std::string currentField_;
    const Field& field(const std::string&);
    Json fieldStats() const;
    Image dfg_;
    Image sheen_;
    uint sheenTable();
    const ProbeData& panorama(const std::string&);
    void environmentMaps(const World&);
    std::map<std::string, std::shared_ptr<Model>, std::less<>> models_;
    std::map<std::string, std::shared_ptr<Instances>, std::less<>> placements_;
    std::map<const RawBuffer*, uint> references_;
    std::map<const std::vector<Mat4>*, uint> palettes_;
    std::map<std::string_view, uint> paletteValues_;
    PosePool poses_;
    std::vector<uint8_t> mask_;
    std::vector<float> morph_;
    struct Alpha {
        DrawData data;
        float distance;
        uint64_t owner;
#ifdef IFSCAPE_DEV
        SurfaceInfo surface;
#endif
    };
    std::vector<Alpha> alpha_;
    const Model& model(const std::string&);
    const Instances& instances(const std::string&);
    void add(const Mesh&, const Mat4&, bool distant, float weight, float terrainWeight = 0);
    void environment(const Context&, Viewport);
    void material(DrawData&, const Mesh&, const SurfaceMaps<Image>&);
    uint palette(const std::vector<Mat4>&);
    Box shape(DrawData&, const MorphGeometry&, const Pose&);
    uint64_t triangles_{}, fragments_{}, geometryBytes_{}, reduced_{}, sharedGeometry_{};
    double time_{};
    uint64_t owner_{};
};
} // namespace ifscape::render::dx12
