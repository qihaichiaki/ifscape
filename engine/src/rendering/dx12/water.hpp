#pragma once
#include "scene.hpp"
#include "surface.hpp"

namespace ifscape::render::dx12 {
class Water {
    struct Sun {
        Sun(Device&, int w, int h);
        ColorSurface light;
        Heap dsv;
        Resource depth;
    };
    std::shared_ptr<Sun> sun_;
    Pipeline shade_;
    std::shared_ptr<RawBuffer> grid_;
    Pipeline passes_[3][3][2];
    bool active_{}, traced_{}, motion_{};
    uint poolCount_{}, impulseCount_{};

  public:
    int draw(Device&, const Context&, const SceneData&, bool traced, Viewport, CpuView hdr, CpuView velocity, CpuView z,
             uint samples);
    Json stats() const;
    size_t bytes() const { return sun_ ? size_t(sun_->light.width) * sun_->light.height * 8 : 0; }
};
} // namespace ifscape::render::dx12
