#pragma once
#include "indirect.hpp"
#include "rays.hpp"
#include "temporal.hpp"
#include "coverage.hpp"
#include "light_grid.hpp"
#include "post.hpp"
#include "ambient.hpp"
#include "reflections.hpp"
#include "effects.hpp"
#include "water.hpp"
#include "clouds.hpp"
#include "live_field.hpp"

namespace ifscape::render::dx12 {
class Stage {
    Device& d_;
    std::shared_ptr<Targets> buffers_;
    Indirect indirect_;
    Temporal temporal_;
    Coverage coverage_;
    LightGrid grid_;
    Post post_;
    Ambient ambient_;
    Reflections reflections_;
    Effects effects_;
    Water water_;
    Clouds clouds_;
    LiveField field_;
    std::unique_ptr<RayScene> rays_;
    bool tracing_{};
    int passes_{};

  public:
    Stage(Device&, Assets&, Images&);
    void trim(const Assets::Names& keep);
    RayScene* activeRays() const { return tracing_ ? rays_.get() : nullptr; }
    void collect() {
        if (rays_)
            rays_->collect();
    }
    Scene scene;
#ifndef IFSCAPE_RELEASE
    Bytes probe(const Context&, const Json&, Json&);
#endif
    int render(const Context&, Viewport, int width, int height, CpuView target, bool continuous);
    Json stats() const;
};
} // namespace ifscape::render::dx12
