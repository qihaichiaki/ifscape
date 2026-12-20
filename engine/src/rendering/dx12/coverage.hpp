#pragma once
#include "scene.hpp"
#include "surface.hpp"
#include <future>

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
    CpuView readOnlyDepth() const { return dsv.cpu(1); }
};

struct Pass;
class Coverage {
    struct MaterialPipeline {
        Pipeline pipeline;
        bool prepared{};
    };
    struct Pipelines {
        Pipeline depth[2], sky;
        // Untraced, traced, and untraced with an illustration prepass.
        MaterialPipeline opaque[2][3][2], alpha[2][2];
    };
    Device& d_;
    const Images& images_;
    Pipelines passes_[3];
    Pipeline mix_[2], composite_;
    std::shared_ptr<Targets> multi_;
    MaterialPipeline* pending_{};
    std::future<Pipeline> job_;
    unsigned prepared_{}, hits_{}, waits_{}, failed_{}, built_{};
    double waitMs_{}, buildMs_{};
    void finish(bool wait);
    void schedule(MaterialPipeline&, const Pass&);
    ID3D12PipelineState* require(MaterialPipeline&, const Pass&);

  public:
    Coverage(Device& d, const Images& images) : d_(d), images_(images) {}
    Targets& plan(Targets& output, uint samples, bool temporal);
    ID3D12PipelineState* depth(uint samples, bool temporal);
    ID3D12PipelineState* opaque(uint samples, bool temporal, bool traced, bool layered, bool prepass);
    ID3D12PipelineState* sky(uint samples);
    void alpha(bool traced, bool layered);
    void composite(Targets& output);
    void resolve(Targets& output, CpuView velocity);
    void anticipate(bool temporal, bool traced);
    Json materials() const;
    size_t bytes() const { return multi_ ? multi_->bytes() : 0; }
    uint samples() const { return multi_ ? multi_->samples : 1; }
};
} // namespace ifscape::render::dx12
