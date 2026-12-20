#pragma once

#include "model.hpp"

namespace ifscape::render {
// One immutable stream can be reused with different geometry, roots, LODs and materials.
// Only pivot bounds and a conservative scale are kept alongside the GL buffer.
struct PlacementBuffer {
    struct Cluster {
        Box pivots;
        float maxScale;
        int first, count;
    };
    explicit PlacementBuffer(Assets& assets, const std::string& path);
    Buffer data;
    uint64_t identity{};
    int count{};
    size_t bytes() const { return size_t(count) * sizeof(Mat4); }
    std::vector<Cluster> clusters;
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
