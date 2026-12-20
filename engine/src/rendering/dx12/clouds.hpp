#pragma once
#include "scene.hpp"
#include "surface.hpp"

namespace ifscape::render::dx12 {
class Clouds {
    struct Cells {
        Cells(Device&, ID3D12PipelineState*);
        View input, output;
        Resource field;
    };
    Device& d_;
    Pipeline noise_, layer_, attenuation_;
    std::shared_ptr<Cells> field_;
    std::shared_ptr<ColorSurface> sky_, sea_, shade_;
    uint steps_{}, secondary_{};
    void image(std::shared_ptr<ColorSurface>&, int w, int h, DXGI_FORMAT format = hdrFormat);

  public:
    explicit Clouds(Device& d) : d_(d) {}
    void plan(SceneData&, const Context&, Viewport);
    int render(GpuAddress, Viewport);
    size_t bytes() const;
    Json stats() const;
};
} // namespace ifscape::render::dx12
