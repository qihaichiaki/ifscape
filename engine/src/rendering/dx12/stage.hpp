#pragma once
#include "indirect.hpp"

namespace ifscape::render::dx12 {
class Stage {
    struct Targets {
        Targets(Device&, int, int);
        int width, height;
        Heap rtv, dsv;
        Resource color, depth;
        View hdr, z;
    };
    Device& d_;
    std::shared_ptr<Targets> buffers_;
    Indirect indirect_;
    Pipeline solid_, transparent_, sky_, resolve_;
    int passes_{};

  public:
    Stage(Device&, Assets&, Images&);
    Scene scene;
    int render(const Context&, Viewport, int width, int height, CpuView target, bool continuous);
    CpuView depth() const { return buffers_->dsv.cpu(0); }
    Json stats() const;
};
} // namespace ifscape::render::dx12
