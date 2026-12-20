#pragma once
#include "mesh_source.hpp"

namespace ifscape::render::detail {
using ClusterBlock = std::span<const uint8_t>;
size_t clusterBytes(ClusterBlock encoded);
struct ClusterBudget {
    uint32_t candidates{}, commands{};
};
ClusterBudget decodeClusters(ClusterBlock encoded, std::span<uint8_t> destination, std::span<const MeshVertex> vertices,
                             std::span<const uint32_t> indices);
} // namespace ifscape::render::detail
