#pragma once
#include "scene.hpp"
#include "surface.hpp"

namespace ifscape::render::dx12 {
// Single-sample output is kept through post. All scene meshes can
// share the same multisample depth, including after temporal resolve.
struct Targets {
    Targets(Device&, int, int, uint samples = 1, bool motion = false);
    int width, height;
    uint samples;
    Heap rtv, dsv;
    Resource color, depth;
    View hdr, z;
    std::unique_ptr<ColorSurface> velocity;
    size_t bytes() const;
    CpuView depthTarget() const { return dsv.cpu(0); }
};

class Coverage {
    struct Pipelines {
        Pipeline depth[2], opaque[2][2][2], sky, alpha[2][2];
    };
    Device& d_;
    Pipelines passes_[3];
    Pipeline mix_[2], composite_;
    std::shared_ptr<Targets> multi_;

  public:
    explicit Coverage(Device& d) : d_(d) {}
    Targets& plan(Targets& output, uint samples, bool temporal);
    ID3D12PipelineState* depth(uint samples, bool temporal);
    ID3D12PipelineState* opaque(uint samples, bool temporal, bool traced, bool layered);
    ID3D12PipelineState* sky(uint samples);
    void alpha(bool traced, bool layered);
    void composite(Targets& output);
    void resolve(Targets& output, CpuView velocity);
    size_t bytes() const { return multi_ ? multi_->bytes() : 0; }
    uint samples() const { return multi_ ? multi_->samples : 1; }
};
} // namespace ifscape::render::dx12
