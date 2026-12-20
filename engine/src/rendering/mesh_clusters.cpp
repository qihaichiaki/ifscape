#include "mesh_clusters.hpp"
#include "assets/cluster_layout.hpp"
#include <meshoptimizer.h>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <stdexcept>
#include <vector>

namespace ifscape::render::detail {
namespace {
using namespace ifscape::clusters;
void require(bool ok) {
    if (!ok)
        throw std::runtime_error("invalid or stale GLB cluster data; rebuild from the original with asset clusters");
}
template <class T> T record(ClusterBlock src, size_t index) {
    T data;
    std::memcpy(&data, src.data() + index * sizeof(T), sizeof(T));
    return data;
}
template <class T> void bounds(const T& row) {
    require(std::isfinite(row.x) && std::isfinite(row.y) && std::isfinite(row.z) && std::isfinite(row.r) && row.r >= 0);
}
size_t prefix(const Header& h) {
    return (size_t(1) + h.groups + h.clusters) * 32;
}
Header read(ClusterBlock src) {
    require(src.size() >= sizeof(Header));
    const Header h = record<Header>(src, 0);
    require(h.magic == signature && h.groups && h.groups <= h.clusters && h.depth <= 64 &&
            h.clusters <= h.indices / 3 && h.indices % 3 == 0 && h.indices >= h.original &&
            h.indices <= uint64_t(h.original) * 8 && prefix(h) + h.indices / 3 + 17 <= src.size() &&
            prefix(h) + size_t(h.indices) * 4 <= UINT32_MAX);
    return h;
}
} // namespace
size_t clusterBytes(ClusterBlock encoded) {
    if (encoded.empty())
        return 0;
    const auto h = read(encoded);
    return prefix(h) + size_t(h.indices) * 4;
}
ClusterBudget decodeClusters(ClusterBlock encoded, std::span<uint8_t> destination, std::span<const MeshVertex> vertices,
                             std::span<const uint32_t> indices) {
    if (encoded.empty())
        return {};
    const auto h = read(encoded);
    const auto bytes = prefix(h);
    require(h.vertices == vertices.size() && h.original == indices.size() &&
            bytes + size_t(h.indices) * 4 <= destination.size());
    Stamp stamp;
    for (const auto& v : vertices)
        stamp.vertex(v.position.x, v.position.y, v.position.z);
    for (auto i : indices)
        stamp.add(i);
    require(stamp.value == h.stamp);
    U next = 0, offset = 0, original = 0;
    std::vector<U> available(h.groups);
    U commands = h.clusters;
    for (U group = 0; group < h.groups; ++group) {
        const auto g = record<Group>(encoded, 1 + group);
        bounds(g);
        require(std::isfinite(g.error) && g.error >= 0 && g.level <= h.depth && g.first == next && g.count &&
                g.count <= h.clusters - next);
        for (U j = 0; j < g.count; ++j) {
            auto c = record<Cluster>(encoded, 1 + h.groups + next++);
            bounds(c);
            require(c.group == group && (c.child == UINT32_MAX || c.child < group) && c.start == offset && c.count &&
                    c.count % 3 == 0 && c.count <= 384 && c.count <= h.indices - offset);
            // The cut requires detail(group) && !detail(child). Match a
            // coarse cluster to one unpaired member of its child group.
            // Each disjoint pair can emit at most one command. This bound
            // also holds for non-monotone errors and partially hidden cuts.
            if (c.child != UINT32_MAX && available[c.child]) {
                --available[c.child];
                --commands;
            } else
                ++available[group];
            if (c.child == UINT32_MAX)
                original += c.count;
            offset += c.count;
        }
    }
    require(next == h.clusters && offset == h.indices && original == h.original);
    std::memcpy(destination.data(), encoded.data(), bytes);
    auto* dst = reinterpret_cast<U*>(destination.data() + bytes);
    require(meshopt_decodeIndexBuffer(dst, h.indices, sizeof(U), encoded.data() + bytes, encoded.size() - bytes) == 0);
    require(std::all_of(dst, dst + h.indices, [&](U i) { return i < h.vertices; }));
    return {h.clusters, commands};
}
} // namespace ifscape::render::detail
