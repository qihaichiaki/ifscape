#pragma once
#include "scene.hpp"

namespace ifscape::render::dx12 {
class LightGrid {
    struct Masks {
        explicit Masks(Device& d, size_t n);
        View view;
        Resource bits;
        size_t capacity;
    };
    Device& d_;
    Pipeline mark_;
    std::shared_ptr<Masks> masks_;

  public:
    explicit LightGrid(Device&);
    void plan(SceneData&);
    void build(const SceneData&, GpuAddress frame, GpuAddress lights);
    Json stats(const SceneData&) const;
};
} // namespace ifscape::render::dx12
