#pragma once
#include "scene.hpp"
#include "surface.hpp"

namespace ifscape::render::dx12 {
class Ambient {
    struct Surfaces {
        Surfaces(Device&, int, int);
        ColorSurface normals, mask, scratch;
    };
    Device& d_;
    std::shared_ptr<Surfaces> buffers_;
    Pipeline surface_, motion_, trace_, smooth_;
    uint samples_{};

  public:
    explicit Ambient(Device& d) : d_(d) {}
    void plan(SceneData&, bool enabled, int w, int h, uint depth);
    void bind(CpuView depth, bool temporal);
    void shade(ID3D12Resource* depth);
    bool active() const { return bool(buffers_); }
    size_t bytes() const;
    Json stats() const;
};
} // namespace ifscape::render::dx12
