#pragma once
#include "scene.hpp"
#include "surface.hpp"
#include "shutter.hpp"
#include <unordered_map>

namespace ifscape::render::dx12 {
struct Targets;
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
        uint64_t tick{};
        float delay{};
        Camera3D camera;
        Mat4 vp{1};
        Vec3 wind{};
        Vec2 breeze{};
        Vec4 brushExtent{};
        std::array<Vec4, FoliageTrail::capacity * 2> brushes{};
        std::vector<Mat4> bones;
        std::vector<float> shapes;
        std::unordered_map<Key, MotionData, Key::Hash> items;
    };
    struct Accumulation {
        static constexpr auto signalFormat = DXGI_FORMAT_R8G8_UINT;
        ColorSurface history[2], signal[2];
        Accumulation(Device& d, int x, int y)
            : history{{d, x, y}, {d, x, y}}, signal{{d, x, y, signalFormat}, {d, x, y, signalFormat}} {}
    };
    struct Surfaces {
        ColorSurface velocity;
        std::unique_ptr<Accumulation> aa;
        Surfaces(Device& d, int w, int h, int x, int y, bool accumulate) : velocity(d, w, h) {
            if (accumulate)
                aa = std::make_unique<Accumulation>(d, x, y);
        }
    };
    Device& d_;
    Shutter shutter_;
    std::shared_ptr<Surfaces> buffers_;
    Pipeline filter_, upscale_;
    int coverage_{1};
    Snapshot snapshots_[2];
    std::vector<MotionData> motion_;
    uint slot_{}, age_{}, tracked_{}, moving_{}, skins_{}, shapes_{};
    const Context* context_{};
    uint64_t tick_{};
    Viewport rect_{};
    const char* reset_{};
    Vec2 jitter_{};
    bool requested_{}, active_{}, scaled_{};
    void track(Scene& scene, Snapshot& next, const Snapshot& last);

  public:
    explicit Temporal(Device& d) : d_(d), shutter_(d) {}
    bool begin(const Context&, Scene&, Viewport, Viewport display, int w, int h, bool continuous);
    uint reconstructed() const {
        if (!scaled_)
            return 0;
        return shutter_.active() ? shutter_.view() : buffers_->aa->history[slot_].view.id();
    }
    CpuView writeVelocity() const { return active_ ? buffers_->velocity.write(d_) : CpuView{}; }
    void resolve(Targets&, uint raster, uint samples, GpuAddress frame);
    const Shutter& shutter() const { return shutter_; }
    Json stats() const;
    size_t bytes() const;
};
} // namespace ifscape::render::dx12
