#pragma once
#include "pipeline.hpp"

namespace ifscape::render {
// Current opaque samples are read before ray traversal. Only the
// difference from the environment specular lobe is composited back.
class Reflections {
  public:
    explicit Reflections(Assets& assets);
    static bool supported();
    static bool fits(Viewport v);
    void prepare(Viewport v, int samples);
    Program& material(Assets& assets);
    void begin(bool motion) const;
    void end(bool motion) const;
    void apply(const Context& c, const Pipeline& pipeline, Vec2 jitter, FrameTimer& timer);
    size_t bytes() const;

  private:
#ifndef __EMSCRIPTEN__
    static constexpr int levels = 6;
    int width_ = 0, height_ = 0, samples_ = 0;
    size_t storage_ = 0;
    std::array<Image, 3> layers_;
    std::optional<std::array<Renderbuffer, 3>> multisample_;
    Framebuffer resolve_;
    Target rays_, radii_;
    std::optional<Target> scratch_;
    VertexArray screen_;
    Buffer hierarchy_;
    Program reduce_, trace_, filter_;
    std::optional<Program> material_;
#endif
};
} // namespace ifscape::render
