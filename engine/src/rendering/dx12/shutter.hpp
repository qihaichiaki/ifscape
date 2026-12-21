#pragma once
#include "scene.hpp"
#include "surface.hpp"

namespace ifscape::render::dx12 {
// Velocity is measured in the scene viewport. Shutter integration runs in
// display pixels, before translucent effects, the lens, and the canvas.
class Shutter {
    struct Tiles {
        Resource buffer;
        View view;
        int w, h;
        Tiles(Device&, int, int);
    };
    Device& d_;
    Pipeline reduce_, filter_;
    std::shared_ptr<Tiles> tiles_;
    std::shared_ptr<ColorSurface> scratch_;
    float angle_{}, step_{};
    uint radius_{};
    bool enabled_{};

  public:
    explicit Shutter(Device& d) : d_(d) {}
    void plan(float degrees, float step, int w, int h, bool scratch);
    bool active() const { return enabled_; }
    uint view() const { return scratch_->view.id(); }
    void render(GpuAddress frame, uint color, uint velocity, bool scaled, CpuView target = {});
    void copyBack(ID3D12Resource* output);
    size_t bytes() const;
    Json stats() const;
};
} // namespace ifscape::render::dx12
