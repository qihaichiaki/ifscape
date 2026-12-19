#pragma once
#include "lighting.hpp"
#include "pipeline.hpp"

namespace ifscape::render {
// One camera-relative polar grid. The wave field uses absolute coordinates,
// so the mesh can follow a moving camera without making the sea move with it.
class Sea {
public:
    explicit Sea(Assets& assets);
    int draw(const Context& ctx,const Mat4& vp,const Pipeline& pipeline,
             const Shadows& shadows,const LightGrid& lights);
private:
    static constexpr int sectors=320, rings=148;
    Program shader_;
    VertexArray grid_;
    Buffer indices_;
};
} // namespace ifscape::render
