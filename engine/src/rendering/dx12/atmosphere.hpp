#pragma once
#include "scene.hpp"

namespace ifscape::render::dx12 {
class Atmosphere {
  public:
    explicit Atmosphere(Device& d) : d_(d) {}
    void plan(SceneData&, const Environment&);
    void render(GpuAddress frame);
    Json stats() const;
    size_t bytes() const;

  private:
    Device& d_;
    struct Tables;
    std::shared_ptr<Tables> tables_;
    Pipeline light_, scatter_, view_, diffuse_;
    Vec3 density_{}, albedo_{};
    Vec4 viewKey_{};
    uint64_t cancellations_{};
    bool sunChanged_{}, scatterChanged_{}, viewChanged_{};
};
} // namespace ifscape::render::dx12
