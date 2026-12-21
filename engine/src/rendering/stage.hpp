#pragma once
#include "model.hpp"
#include "instances.hpp"
#include "irradiance.hpp"
#include "morph.hpp"
#include "pipeline.hpp"
#include "lighting.hpp"
#include "sea.hpp"
#include "clouds.hpp"
#include "effects.hpp"
#include "probes.hpp"
#include "shadow_cache.hpp"
#include "temporal.hpp"
#include "horizon.hpp"
#include "reflections.hpp"
#include "pose_pool.hpp"

namespace ifscape::render {
class Stage {
public:
  Stage(Assets& assets, Textures& bank, FrameTimer& timer);
  void prepare(const World& world);
  void preload(const std::string& file);
  void trim(const Assets::Names& keep, std::set<const Texture*>& referenced);
  void clearFrame();
  int draw(const Context& ctx, Viewport viewport, bool continuous);
#if !defined(IFSCAPE_RELEASE) && !defined(__EMSCRIPTEN__)
    Bytes probe(const Context& ctx,const Json& settings,Json& report);
#endif
#ifdef IFSCAPE_DEV
    Program pickShader() const { return Program(shader_,Program::PickShader::Mesh); }
    void pick(const Context& ctx,Program& program,const PickPalette& ids);
#endif
    Json stats() const;
private:
  enum class Pass { Shadow, Reflection, Surface, Opaque, Transparent, Focus, Pick };
  struct Item {
      const Primitive* geometry;
      const Mesh* mesh;
#ifdef IFSCAPE_DEV
        const std::string* modelFile;
#endif
        const Material3D* surface;
        const Texture* base;
        const std::vector<Mat4>* palette;
        MorphStreams::Binding* morph;
        Mat4 transform;
        Box box;
        float distance,transition;
        bool transparent, mirrored;
        Probes::Pair probes{};
        uint64_t owner{};
        const PlacementBuffer* stream{};
        const Mat4* node{};
        int first{}, count{1};
        Vec4 band{};
        float terrainWeight{};
        float nearFade{};
    };
    struct Instance { Mat4 transform; Vec4 color; float transition; };
    Assets& assets_;
    Textures& textures_;
    FrameTimer& timer_;
    Program shader_, depth_, sky_;
    std::optional<Program> focus_;
    Pipeline pipeline_;
    Shadows shadows_;
    LightGrid lights_;
    ShadowCache history_;
    std::optional<Temporal> temporal_;
    bool temporalActive_{}, temporalRequested_{};
    std::optional<Horizon> horizon_;
    bool horizonActive_{};
    std::optional<Reflections> reflections_;
    bool reflectionRequested_{}, reflectionActive_{};
    int surfaceCalls_{};
    std::optional<Sea> sea_;
    std::optional<Clouds> clouds_;
    Effects effects_;
    Probes probes_;
    std::map<std::string, IrradianceField> fields_;
    const IrradianceField* activeField_{};
    bool fieldRequested_{};
    const IrradianceField* field(const std::string& file);
    Json fieldStats() const;
    struct BakePass {
        Program& program;
        const IrradianceField* previous;
        float range;
    };
#if !defined(IFSCAPE_RELEASE) && !defined(__EMSCRIPTEN__)
    Bytes bakeField(struct ProbeRequest& request, Json& report);
#endif
    VertexArray empty_;
    Buffer bones_,instances_;
    std::map<std::string,Model> models_;
    std::map<std::string, PlacementBuffer> placements_;
    PlacementLayout placementLayout_;
    Vec3 viewer_{};
    Vec4 cutaway_{0}, cutawaySize_{0};
    std::vector<uint8_t> visibleNodes_; // scratch reused for every filtered submission
    MorphStreams morphs_;
    std::vector<Item> items_;
    std::vector<Mesh> fragments_;
    std::vector<const Item*> queue_;
    std::vector<Instance> group_;
    PosePool poses_;
    unsigned serial_{};
    Vec2 wind_{};
    double time_{};
    int calls_{}, mirrorCalls_{}, shadowCalls_{}, placementDraws_{};
    int64_t triangles_{}, visible_{}, batched_{}, culled_{}, reduced_{}, shadowTriangles_{}, rejected_{},
        placementCount_{};
    Model& asset(const std::string& file);
    const PlacementBuffer& placements(const std::string& file);
    void place(const PlacementBuffer& stream, Item item, const Mat4& root, const Mat4& node, bool far);
    void describePlacements(Json& result) const;
    const Target& lightFrame(const Context& ctx, Viewport viewport, bool continuous = false);
    void enqueue(const Mesh& mesh, const Mat4& matrix, Vec3 eye, bool far, float transition, bool lit,
                 uint64_t owner = 0, float terrainWeight = 0);
    void gather(const Context& ctx,bool effects);
    void fragments(const Context& ctx);
    void buildQueue(const Mat4& vp, Pass pass);
    void drawShadow(ShadowView view, int slot);
    void renderPass(Program& program,const Mat4& vp,Pass pass
#ifdef IFSCAPE_DEV
                    ,const PickPalette* ids=nullptr
#endif
    );
    void view(const Context& ctx, const Target& target, const Mat4& vp, Vec3 eye, std::optional<Vec4> clip = {},
              const BakePass* bake = nullptr);
    void shadowMaps(const Context& c);
    void uploadGroup(const Primitive& geometry);
};
} // namespace ifscape::render
