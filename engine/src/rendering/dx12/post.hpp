#pragma once
#include "scene.hpp"
#include "surface.hpp"
#include "lens.hpp"

namespace ifscape::render::dx12 {
class Post {
    static constexpr uint levels = 5;
    Device& d_;
    Pipeline down_, up_, grade_, filter_, present_;
    Pipeline scatter_, shadowScatter_;
    std::shared_ptr<ColorSurface> medium_;
    std::array<std::shared_ptr<ColorSurface>, levels> bloom_;
    std::shared_ptr<ColorSurface> display_;
    ColorSurface& resize(std::shared_ptr<ColorSurface>&, int, int, DXGI_FORMAT);
    uint glow(Viewport, uint hdr);
    int calls_{};

  public:
    explicit Post(Device&);
    Lens lens;
    int render(const Context&, Viewport, uint hdr, uint z, CpuView target, const SceneData&, bool traced);
    size_t bytes() const;
    Json stats() const;
};
} // namespace ifscape::render::dx12
