#pragma once
#include "pipeline.hpp"

namespace ifscape::render {
class Horizon {
  public:
    explicit Horizon(Assets& assets);
    static bool enabled(const Environment& env);
    void begin(Viewport viewport, const Camera3D& camera);
    void resolve(const Context& c, Vec2 offset, int phase);
    static void bind(Program& shader, const Horizon* horizon, float strength);
    size_t bytes() const;
    Program surface;

  private:
    Program integrate_, filter_;
    VertexArray screen_;
    Target geometry_, raw_, filtered_;
};
} // namespace ifscape::render
