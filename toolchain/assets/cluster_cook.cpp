#include <meshoptimizer.h>
#define CLUSTERLOD_IMPLEMENTATION
#include <clusterlod.h>
#include "../../engine/src/assets/cluster_layout.hpp"
#include <cstdint>
#include <cmath>
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <vector>

namespace {
using namespace ifscape::clusters;
struct Vertex {
    float position[3], normal[3], uv[2];
};
static_assert(sizeof(Vertex) == 32);

struct Hierarchy {
    std::vector<Group> groups;
    std::vector<Cluster> clusters;
    std::vector<U> indices;
    U depth{};
    static int append(void* opaque, clodGroup group, const clodCluster* parts, size_t count) {
        auto& h = *static_cast<Hierarchy*>(opaque);
        const auto id = U(h.groups.size());
        const auto& b = group.simplified;
        h.depth = std::max(h.depth, U(group.depth));
        h.groups.push_back(
            {b.center[0], b.center[1], b.center[2], b.radius, b.error, U(group.depth), U(h.clusters.size()), U(count)});
        for (size_t k = 0; k < count; ++k) {
            auto& p = parts[k];
            const auto& s = p.bounds;
            if (h.indices.size() + p.index_count > std::numeric_limits<U>::max())
                throw std::runtime_error("cluster payload too large");
            h.clusters.push_back({s.center[0], s.center[1], s.center[2], s.radius, id, U(p.refined),
                                  U(h.indices.size()), U(p.index_count)});
            h.indices.insert(h.indices.end(), p.indices, p.indices + p.index_count);
        }
        return int(id);
    }
};
template <class T> void dump(std::ostream& out, const std::vector<T>& v) {
    out.write(reinterpret_cast<const char*>(v.data()), std::streamsize(v.size() * sizeof(T)));
}
// The caller owns both scratch files. Input is one validated, indexed static primitive.
void cook() {
    std::ifstream src("primitive.bin", std::ios::binary);
    src.exceptions(std::ios::badbit | std::ios::failbit);
    U info[2];
    src.read(reinterpret_cast<char*>(info), sizeof(info));
    const U nv = info[0], ni = info[1];
    if (!nv || !ni || ni % 3 || nv > 16000000 || ni > 48000000)
        throw std::runtime_error("invalid triangle counts");
    std::vector<Vertex> vertices(nv);
    std::vector<U> indices(ni);
    src.read(reinterpret_cast<char*>(vertices.data()), nv * sizeof(Vertex));
    src.read(reinterpret_cast<char*>(indices.data()), ni * sizeof(U));
    for (auto i : indices)
        if (i >= nv)
            throw std::runtime_error("index outside primitive");
    for (auto& v : vertices) {
        for (auto f : v.position)
            if (!std::isfinite(f))
                throw std::runtime_error("invalid position");
        for (auto f : v.normal)
            if (!std::isfinite(f))
                throw std::runtime_error("invalid normal");
        for (auto f : v.uv)
            if (!std::isfinite(f))
                throw std::runtime_error("invalid uv");
    }
    clodConfig config = clodDefaultConfig(128);
    config.optimize_bounds = true;
    config.simplify_fallback_sloppy = false;
    config.simplify_preserve_folds = true;
    clodMesh mesh{};
    mesh.indices = indices.data();
    mesh.index_count = ni;
    mesh.vertex_positions = vertices[0].position;
    mesh.vertex_positions_stride = sizeof(Vertex);
    mesh.vertex_count = nv;
    const float weights[] = {.5f, .5f, .5f, 1.f, 1.f};
    mesh.vertex_attributes = vertices[0].normal;
    mesh.vertex_attributes_stride = sizeof(Vertex);
    mesh.attribute_weights = weights;
    mesh.attribute_count = 5;
    mesh.attribute_protect_mask = 31;
    // Primitives may meet at a sharp seam, or against a separately
    // authored module. Keep their original boundary positions and indices.
    std::vector<unsigned char> locks(nv, 0);
    std::vector<uint64_t> edges;
    edges.reserve(ni);
    for (U i = 0; i < ni; i += 3)
        for (U j = 0; j < 3; ++j) {
            const U a = indices[i + j], b = indices[i + (j + 1) % 3];
            edges.push_back((uint64_t(std::min(a, b)) << 32) | std::max(a, b));
        }
    std::sort(edges.begin(), edges.end());
    for (size_t a = 0, b = 0; a < edges.size(); a = b) {
        for (b = a + 1; b < edges.size() && edges[b] == edges[a]; ++b) {
        }
        if (b - a != 2) {
            locks[U(edges[a])] |= meshopt_SimplifyVertex_Lock;
            locks[U(edges[a] >> 32)] |= meshopt_SimplifyVertex_Lock;
        }
    }
    std::vector<uint64_t>().swap(edges);
    mesh.vertex_lock = locks.data();
    Hierarchy result;
    clodBuild(config, mesh, &result, Hierarchy::append);
    Stamp stamp;
    for (const auto& v : vertices)
        stamp.vertex(v.position[0], v.position[1], v.position[2]);
    for (auto index : indices)
        stamp.add(index);
    const Header header = {
        signature,    nv,         ni, U(result.groups.size()), U(result.clusters.size()), U(result.indices.size()),
        result.depth, stamp.value};
    std::ofstream out("hierarchy.bin", std::ios::binary | std::ios::trunc);
    out.exceptions(std::ios::badbit | std::ios::failbit);
    out.write(reinterpret_cast<const char*>(&header), sizeof(header));
    dump(out, result.groups);
    dump(out, result.clusters);
    std::vector<unsigned char> encoded(meshopt_encodeIndexBufferBound(result.indices.size(), nv));
    const auto bytes =
        meshopt_encodeIndexBuffer(encoded.data(), encoded.size(), result.indices.data(), result.indices.size());
    if (!bytes)
        throw std::runtime_error("could not encode cluster indices");
    out.write(reinterpret_cast<const char*>(encoded.data()), std::streamsize(bytes));
    out.close();
}
} // namespace
int main() {
    try {
        cook();
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << "\n";
        return 1;
    }
}
