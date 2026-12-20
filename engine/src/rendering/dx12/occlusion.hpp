#pragma once
#include "coverage.hpp"
#include "indirect.hpp"

namespace ifscape::render::dx12 {
// An occluder is submitted with the real mesh and material coverage of
// this frame. Its bounds only affect selection, never the depth written.
class Occlusion {
    struct Candidate {
        uint draw;
        float priority;
    };
    struct Pyramid {
        Resource buffer;
        uint pitch, rows;
        size_t bytes;
        Pyramid(Device&, uint w, uint h);
    };
    Device& d_;
    Pipeline fine_, coarse_;
    std::shared_ptr<Pyramid> levels_;
    std::vector<Candidate> candidates_;
    uint triangles_{}, submissions_{};
    const Context* context_{};
    Camera3D camera_;
    uint64_t tick_{}, resume_{}, probe_{}, pending_{};
    uint minimum_{};
    bool resting_{};
    bool scheduled(const Context&, const Indirect&, bool continuous);
    bool select(const Scene&);
    void render(const Scene&, Coverage&, Targets&, bool temporal);

  public:
    explicit Occlusion(Device& d) : d_(d) {}
    void build(const Context&, const Scene&, const Indirect&, Coverage&, Targets& single, Targets& raster,
               bool continuous, bool temporal, GpuAddress frame, GpuAddress draws, GpuAddress bones, GpuAddress morphs);
    DepthChain depth() const;
    size_t bytes() const { return levels_ ? levels_->bytes : 0; }
    uint submissions() const { return submissions_; }
    Json stats() const;
};
} // namespace ifscape::render::dx12
