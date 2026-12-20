#pragma once
#include "scene.hpp"
#include "surface.hpp"
#include <unordered_map>

namespace ifscape::render::dx12 {
class Temporal {
    struct Key {
        uint64_t owner, index;
        uint stream;
        bool operator==(const Key&) const = default;
        struct Hash {
            size_t operator()(const Key& k) const {
                return (k.owner * 0x9e3779b97f4a7c15ull) ^ k.index ^ (uint64_t(k.stream) << 19);
            }
        };
    };
    struct Snapshot {
        Camera3D camera;
        Mat4 vp{1};
        Vec3 wind{};
        std::vector<Mat4> bones;
        std::vector<float> shapes;
        std::unordered_map<Key, MotionData, Key::Hash> items;
    };
    struct Surfaces {
        ColorSurface velocity, history[2];
        Surfaces(Device& d, int w, int h) : velocity(d, w, h), history{{d, w, h}, {d, w, h}} {}
    };
    Device& d_;
    std::shared_ptr<Surfaces> buffers_;
    Pipeline filter_, solid_, traced_;
    Snapshot snapshots_[2];
    std::vector<MotionData> motion_;
    uint slot_{}, age_{}, tracked_{}, moving_{}, skins_{}, shapes_{};
    const Context* context_{};
    uint64_t tick_{};
    Viewport rect_{};
    const char* reset_{};
    Vec2 jitter_{};
    bool requested_{}, active_{};
    void track(Scene& scene, Snapshot& next, const Snapshot& last);

  public:
    explicit Temporal(Device& d) : d_(d) {}
    bool begin(const Context&, Scene&, Viewport, int w, int h, bool continuous, bool traced);
    ID3D12PipelineState* attach(CpuView hdr, CpuView z, bool traced);
    CpuView velocityTarget() const { return active_ ? buffers_->velocity.rtv.cpu(0) : CpuView{}; }
    void resolve(ID3D12Resource* color, uint hdr);
    Json stats() const;
    size_t bytes() const;
};
} // namespace ifscape::render::dx12
