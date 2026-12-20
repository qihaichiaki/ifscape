#pragma once
#include "indirect.hpp"
#include "rays.hpp"
#include "temporal.hpp"
#include "light_grid.hpp"
#include "post.hpp"
#include "ambient.hpp"
#include "reflections.hpp"
#include "effects.hpp"
#include "water.hpp"
#include "clouds.hpp"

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
    Temporal temporal_;
    LightGrid grid_;
    Post post_;
    Ambient ambient_;
    Reflections reflections_;
    Effects effects_;
    Water water_;
    Clouds clouds_;
    Pipeline solid_, transparent_, sky_;
    Pipeline shadowSolid_, shadowAlpha_;
    Pipeline depthOnly_, motionDepth_;
    std::unique_ptr<RayScene> rays_;
    bool tracing_{};
    int passes_{};

  public:
    Stage(Device&, Assets&, Images&);
    Scene scene;
    int render(const Context&, Viewport, int width, int height, CpuView target, bool continuous);
    CpuView depth() const { return buffers_->dsv.cpu(0); }
    Json stats() const;
};
} // namespace ifscape::render::dx12
