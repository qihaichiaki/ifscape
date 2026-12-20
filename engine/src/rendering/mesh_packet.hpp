#pragma once
#include "mesh_source.hpp"
#include "bc7.hpp"

namespace ifscape::render {
// A self-contained GLB decoded on the media worker. Only CPU data crosses
// threads. No pointers into cgltf documents or the active session survive.
struct MeshPacket {
    struct Part : MeshPart {
        SurfaceMaps<std::string> material;
        unsigned vertices{}, vertexStart{}, indexStart{};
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
    Bytes geometry;
    size_t allocation{};
};

PreparedGeometry prepareMesh(const Paths&, const std::string&, std::span<const uint8_t>, size_t limit,
                             const bc7::Index*);
} // namespace ifscape::render
