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
    Pipeline passes_[2][2];
    bool active_{}, traced_{}, motion_{};

  public:
    int draw(Device&, const Context&, const SceneData&, bool traced, Viewport, CpuView hdr, CpuView velocity,
             CpuView z);
    Json stats() const;
};
} // namespace ifscape::render::dx12
