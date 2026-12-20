#pragma once
#include "pipeline.hpp"
#include <span>
#include <unordered_map>

namespace ifscape::render {
// History belongs to one continuously presented game view. An observer or
// reflected camera never rotates these slots, even while the game is held.
class Temporal {
  public:
    explicit Temporal(Assets& assets, bool specular = false);
    bool reflections;
    static bool supported();
    void begin(const Context& c, Viewport viewport, const Mat4& vp, int coverage);
    void attach(const Target& scene, const Multisample& coverage);
    const Mat4& sampleMatrix() const { return jittered_; }
    Vec2 offset() const { return jitter_; }
    int phase() const { return int((samples_ - 1) % 16); }
    void batch();
    bool compatibleSkin(uint64_t owner, unsigned primitive);
    void append(uint64_t owner, unsigned primitive, const Mat4& model, const std::vector<Mat4>* bones,
                std::span<const float> morph, float sway, uint64_t stream, float terrainWeight);
    float priorTerrain() const { return previous_ ? previous_->terrainWeight : 0.f; }
    void bind(GLuint currentBones);
    void resolve(const Target& scene, const Multisample& coverage);
    size_t bytes() const;
    Json describe() const;
    Program material;

  private:
    struct Frame {
        Mat4 vp{1.f};
        Vec3 wind{};
        Camera3D camera;
        uint64_t stamp{};
        std::vector<std::vector<Mat4>> palettes;
    };
    struct Key {
        uint64_t owner;
        unsigned primitive;
        uint64_t stream;
        bool operator==(const Key&) const = default;
    };
    struct Hash {
        size_t operator()(const Key& k) const {
            return size_t(k.owner) * 0x9e3779b1u + k.primitive + size_t(k.stream) * 0x85ebca6bu;
        }
    };
    struct Surface {
        Mat4 model{0};
        float sway{};
        float terrainWeight{};
        uint64_t stamp{};
        std::vector<float> morph;
        size_t palette{}; // 1-based in the corresponding frame, 0 for rigid
    };
    struct Capture {
        uint64_t stamp{};
        size_t index{};
    };
    size_t snapshot(const std::vector<Mat4>& bones);
    const std::vector<Mat4>& historyBones(const Surface& surface) const;
    using Rows = std::array<Vec4, 3>;
    Program filter_;
    Buffer priorBones_, instances_;
    VertexArray screen_;
    std::optional<Target> motion_;
    int coverage_ = 1;
    std::array<Target, 2> history_;
    std::array<Frame, 2> views_;
    std::unordered_map<Key, std::array<Surface, 2>, Hash> surfaces_;
    std::unordered_map<uintptr_t, Capture> paletteLookup_;
    std::vector<Rows> batch_;
    const Surface* previous_{};
    const Context* context_{};
    const char* reset_{};
    Mat4 jittered_{1.f};
    Vec2 jitter_{};
    uint64_t serial_{}, frame_{}, samples_{}, draw_{};
    size_t write_{}, tracked_{}, invalid_{}, skins_{}, moving_{}, morphChanges_{};
    size_t paletteSplits_{}, paletteUploads_{}, paletteCount_{}, paletteBytes_{};
};
} // namespace ifscape::render
