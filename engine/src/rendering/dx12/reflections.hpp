#pragma once
#include "scene.hpp"
#include "surface.hpp"

namespace ifscape::render::dx12 {
enum class Path { Reflection, Refraction };
class SpecularPass {
    struct Targets {
        Targets(Device& d, int w, int h) : radiance(d, w, h), receiver(d, w, h), line(d, w, h) {}
        ColorSurface radiance, receiver, line;
    };
    Device& d_;
    const bool transmit_;
    std::shared_ptr<Targets> targets_;
    Pipeline trace_[2][2], filter_;
    bool requested_{}, glass_{};
    uint mirrors_{};

  public:
    SpecularPass(Device& d, Path path) : d_(d), transmit_(path == Path::Refraction) {}
    void plan(Scene&, int w, int h);
    void bind(CpuView depth, bool temporal);
    void finish();
    bool active() const { return bool(targets_); }
    size_t bytes() const;
    Json stats() const;
};
} // namespace ifscape::render::dx12
