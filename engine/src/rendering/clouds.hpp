#pragma once
#include "pipeline.hpp"

namespace ifscape::render {
// Tileable base noise is immutable; all animation comes from world time.
// No history buffer is required to capture a given replay tick.
class Clouds {
public:
    explicit Clouds(Assets& assets);
    void march(const Context& c,const Target& target,const Mat4& inverse,Vec3 eye,bool hdr,bool reflection);
    void bind(Program& shader,const Context& c) const;
    size_t bytes() const { return layer_.bytes()+side*side*side*4; }
private:
    static constexpr int side=64;
    Image noise_;
    Target layer_;
    VertexArray screen_;
    Program shader_;
};
} // namespace ifscape::render
