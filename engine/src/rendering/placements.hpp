#pragma once
#include "mesh_source.hpp"

namespace ifscape::render {
struct Placements {
    struct Cluster {
        Box pivots;
        float maxScale;
        int first, count;
    };
    std::vector<Mat4> decode(Assets&, const std::string& path);
    uint64_t identity{};
    int count{};
    size_t bytes() const { return size_t(count) * sizeof(Mat4); }
    std::vector<Cluster> clusters;
};

} // namespace ifscape::render
