#include "mesh_packet.hpp"
#include <stb_image.h>
#include <algorithm>
#include <bit>
#include <cstring>
#include <stdexcept>

namespace ifscape::render {
namespace {
struct SourceOnly {};
void checkRoom(size_t bytes, size_t left) {
    if (bytes > left)
        throw SourceOnly{};
}
size_t align(size_t size, size_t granularity) {
    return (size + granularity - 1) & ~(granularity - 1);
}
MeshPacket::Map decodeMap(const Paths& paths, const ImageSource& src, size_t& left, const bc7::Index* index) {
    MeshPacket::Map map;
    map.key = src.key;
    if (const auto* hash = index ? index->lookup(src.key) : nullptr) {
        const auto file = paths.resolve(std::string(bc7::folder) + *hash + ".dds");
        checkRoom(fs::file_size(file), left);
        map.encoded = readBytes(file, 96 * 1024 * 1024);
        map.levels = bc7::layout(map.encoded);
        map.hash = *hash;
        map.bytes = map.encoded.size() - bc7::header;
        left -= map.encoded.size();
        return map;
    }
    const auto* bytes = src.encoded.data();
    const int n = int(src.encoded.size());
    int w{}, h{}, c{};
    if (!stbi_info_from_memory(bytes, n, &w, &h, &c) || w <= 0 || h <= 0 || w > 16384 || h > 16384)
        throw SourceOnly{};
    checkRoom(size_t(w) * h * 4, left);
    auto* rgba = stbi_load_from_memory(bytes, n, &w, &h, &c, 4);
    if (!rgba)
        throw SourceOnly{};
    map.pixels = {{rgba, stbi_image_free}, w, h};
    left -= map.pixels.bytes();
    for (unsigned i = 0; i < std::bit_width(unsigned(std::max(w, h))); ++i)
        map.bytes += size_t(std::max(1, w >> i)) * std::max(1, h >> i) * 4;
    return map;
}
} // namespace

PreparedGeometry prepareMesh(const Paths& paths, const std::string& name, std::span<const uint8_t> bytes, size_t limit,
                             const bc7::Index* index) {
    if (limit < 4096)
        return {};
    auto packet = std::make_shared<MeshPacket>();
    size_t left = limit;
    std::set<std::string> captured;
    const auto image = [&](const ImageSource& src) {
        if (src.encoded.data() && captured.insert(src.key).second) {
            auto& map = packet->maps.emplace_back(decodeMap(paths, src, left, index));
            packet->allocation += map.bytes;
        }
        return src.key;
    };
    const auto append = [&](const void* data, size_t size) {
        size_t start = packet->geometry.size();
        const auto space = align(size, 16);
        checkRoom(space, left);
        left -= space;
        packet->geometry.resize(start + space);
        std::memcpy(packet->geometry.data() + start, data, size);
        return unsigned(start);
    };
    try {
        decodeInlineModel(bytes, name, packet->rig, packet->dependencies,
                          [&](MeshPart&& part, MaterialSource&& mat, std::span<const MeshVertex> vertices,
                              std::span<const uint32_t> indices) {
                              auto& dst = packet->parts.emplace_back();
                              static_cast<MeshPart&>(dst) = std::move(part);
                              dst.vertices = unsigned(vertices.size());
                              dst.vertexStart = append(vertices.data(), vertices.size_bytes());
                              dst.indexStart = append(indices.data(), indices.size_bytes());
                              if (dst.morph) {
                                  checkRoom(dst.morph->bytes(), left);
                                  left -= dst.morph->bytes();
                              }
                              auto& m = dst.material;
                              static_cast<Surface&>(m) = std::move(mat);
                              m.base = image(mat.base);
                              m.normal = image(mat.normal);
                              m.metalRough = image(mat.metalRough);
                              m.occlusion = image(mat.occlusion);
                              m.glow = image(mat.glow);
                          });
        auto& rig = packet->rig;
        size_t tables = rig.nodes.size() * (sizeof(animation::Node) + sizeof(Mat4)) +
                        packet->parts.size() * sizeof(MeshPacket::Part);
        if (rig.library)
            tables += rig.library->keyBytes;
        for (auto& skin : rig.skins)
            tables += skin.nodes.size() * (sizeof(size_t) + 2 * sizeof(Mat4));
        checkRoom(tables, left);
        left -= tables;
        packet->geometry.shrink_to_fit();
        packet->allocation += align(packet->geometry.size(), 65536);
        return {packet, limit - left, &packet->rig};
    } catch (const SourceOnly&) {
        return {};
    } catch (const std::invalid_argument&) {
        // External buffers need the owning session's dependency snapshot.
        return {};
    }
}
} // namespace ifscape::render
