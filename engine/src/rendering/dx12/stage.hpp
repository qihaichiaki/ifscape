#pragma once
#include "indirect.hpp"
#include "occlusion.hpp"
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
#include "atmosphere.hpp"
#include "live_field.hpp"
#include "caustics.hpp"

namespace ifscape::render::dx12 {
class Stage {
    Device& d_;
    std::shared_ptr<Targets> buffers_;
    Indirect indirect_;
    Occlusion occlusion_;
    Temporal temporal_;
    Coverage coverage_;
    LightGrid grid_;
    Post post_;
    Ambient ambient_;
    SpecularPass reflections_, refractions_;
    Effects effects_;
    Water water_;
    Clouds clouds_;
    Atmosphere atmosphere_;
    LiveField field_;
    Caustics caustics_;
    std::unique_ptr<RayScene> rays_;
    bool tracing_{};
    int passes_{};
#ifdef IFSCAPE_DEV
    struct SurfaceFrame;
    SurfaceFrame* analysis_{};
    Pipeline layers_[2];
    void recordSurfaces(int w, int h);
#endif

  public:
    Stage(Device&, Assets&, Images&);
    void trim(const Assets::Names& keep);
    RayScene* activeRays() const { return tracing_ ? rays_.get() : nullptr; }
    void collect() {
        if (rays_)
            rays_->collect();
    }
    Scene scene;
#ifdef IFSCAPE_DEV
    void analyze(const Context&, Graphics::SurfacePoints, const std::function<void()>&, const Graphics::SurfaceSink&);
    void describeField(Json& result) const { field_.layout(result); }
#endif
#ifndef IFSCAPE_RELEASE
    Bytes probe(const Context&, const Json&, Json&);
#endif
    int render(const Context&, Viewport, int width, int height, CpuView target, bool continuous, float fraction);
    Json stats() const;
};
} // namespace ifscape::render::dx12
