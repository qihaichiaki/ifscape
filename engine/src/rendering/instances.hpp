#pragma once

#include "model.hpp"
#include "placements.hpp"

namespace ifscape::render {
// One immutable stream can be reused with different geometry, roots, LODs and materials.
// Only pivot bounds and a conservative scale are kept alongside the GL buffer.
struct PlacementBuffer : Placements {
    Buffer data;
    explicit PlacementBuffer(Assets&, const std::string&);
};

// A separate VAO avoids retaining a retired instance buffer through a model's
// ordinary VAO. Clear it before trimming either collection.
class PlacementLayout {
  public:
    void bind(const Primitive& primitive, const PlacementBuffer& stream, int first);
    void clear() { vao_.reset(); }

  private:
    std::optional<VertexArray> vao_;
    unsigned geometry_{};
};
} // namespace ifscape::render
