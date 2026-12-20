#pragma once
#include "mesh_source.hpp"
#include "bc7.hpp"

namespace ifscape::render {
// The identity of the decoded vertex/index payload includes its range
// table. Two materials may bind the same bytes; two different index
// layouts must never address the same cached BLAS.
struct PackedGeometry {
    struct Slice {
        uint32_t vertices, indices, vertexStart, indexStart;
        uint32_t clusterStart, clusterCount, clusterBytes, clusterCommands;
    };
    Bytes data;
    std::vector<Slice> ranges;
    std::string key;
    static size_t space(size_t vertices, size_t indices, std::span<const uint8_t> clusters);
    void add(std::span<const MeshVertex>, std::span<const uint32_t>, std::span<const uint8_t> clusters);
    void seal();
};
std::string contentKey(std::span<const uint8_t>);

// A self-contained GLB decoded on the media worker. Only CPU data crosses
// threads. No pointers into cgltf documents or the active session survive.
struct MeshPacket {
    struct Part : MeshPart {
        SurfaceMaps<std::string> material;
    };
    struct Map {
        std::string key, hash;
        ImagePixels pixels;
        Bytes encoded;
        std::vector<bc7::Level> levels;
        size_t bytes{};
    };
    Assets::Names dependencies;
    animation::Rig rig;
    std::vector<Part> parts;
    std::vector<Map> maps;
    PackedGeometry geometry;
    size_t allocation{};
};

PreparedGeometry prepareMesh(const Paths&, const std::string&, std::span<const uint8_t>, size_t limit,
                             const bc7::Index*);
} // namespace ifscape::render
