#pragma once
#include "scene.hpp"
#include "surface.hpp"
#include "lens.hpp"
#include "meter.hpp"

namespace ifscape::render::dx12 {
class Post {
    static constexpr uint levels = 5;
    Device& d_;
    Meter meter_;
    Pipeline down_, up_, grade_, filter_, present_;
    Pipeline scatter_, shadowScatter_;
    std::shared_ptr<ColorSurface> medium_;
    std::array<std::shared_ptr<ColorSurface>, levels> bloom_;
    std::shared_ptr<ColorSurface> display_;
    ColorSurface& resize(std::shared_ptr<ColorSurface>&, int, int, DXGI_FORMAT);
    uint glow(Viewport, uint hdr, uint reconstructed, uint meter);
    int calls_{};

  public:
    explicit Post(Device&);
    Lens lens;
    static bool scattering(const SceneData& frame, GpuAddress tlas) {
        return frame.traceSettings.w > 0 || (tlas && frame.night.w > 0 && frame.sunLight.w > 0);
    }
    int render(const Context&, Viewport, Viewport display, uint hdr, uint z, uint reconstructed, CpuView target,
               const SceneData&, GpuAddress tlas, bool continuous);
    size_t bytes() const;
    Json stats() const;
};
} // namespace ifscape::render::dx12
