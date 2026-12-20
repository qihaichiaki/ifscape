#include "mesh_packet.hpp"
#include "mesh_clusters.hpp"
#include <windows.h>
#include <bcrypt.h>
#include <stb_image.h>
#include <algorithm>
#include <bit>
#include <cstring>
#include <stdexcept>

namespace ifscape::render {
std::string contentKey(std::span<const uint8_t> bytes) {
    // A binary digest never aliases the printable IDs in the BC7 catalogue.
    std::string result(32, '\0');
    if (bytes.size() > ULONG_MAX ||
        BCryptHash(BCRYPT_SHA256_ALG_HANDLE, nullptr, 0, const_cast<PUCHAR>(bytes.data()), ULONG(bytes.size()),
                   reinterpret_cast<PUCHAR>(result.data()), ULONG(result.size())) < 0)
        throw std::runtime_error("Cannot identify a model resource");
    return result;
}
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
    map.hash = contentKey(src.encoded);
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
size_t PackedGeometry::space(size_t v, size_t i, std::span<const uint8_t> clusters) {
    return align(v, 16) + align(i, 16) + align(detail::clusterBytes(clusters), 16);
}
void PackedGeometry::add(std::span<const MeshVertex> vertices, std::span<const uint32_t> indices,
                         std::span<const uint8_t> clusters) {
    const auto vertex = data.size();
    const auto index = vertex + align(vertices.size_bytes(), 16);
    const auto cluster = index + align(indices.size_bytes(), 16);
    const auto decoded = detail::clusterBytes(clusters);
    const auto end = cluster + align(decoded, 16);
    if (end > UINT32_MAX)
        throw std::runtime_error("D3D12 model exceeds a 4 GiB geometry buffer");
    data.resize(end);
    std::memcpy(data.data() + vertex, vertices.data(), vertices.size_bytes());
    std::memcpy(data.data() + index, indices.data(), indices.size_bytes());
    const auto count = detail::decodeClusters(clusters, {data.data() + cluster, decoded}, vertices, indices);
    ranges.push_back({uint32_t(vertices.size()), uint32_t(indices.size()), uint32_t(vertex), uint32_t(index),
                      uint32_t(cluster), count.candidates, uint32_t(decoded), count.commands});
}
void PackedGeometry::seal() {
    static_assert(sizeof(Slice) == 32);
    if (!data.empty())
        key = contentKey(data) +
              contentKey({reinterpret_cast<const uint8_t*>(ranges.data()), ranges.size() * sizeof(Slice)});
}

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
    try {
        decodeInlineModel(bytes, name, packet->rig, packet->dependencies,
                          [&](MeshPart&& part, MaterialSource&& mat, std::span<const MeshVertex> vertices,
                              std::span<const uint32_t> indices, std::span<const uint8_t> clusters) {
                              auto& dst = packet->parts.emplace_back();
                              static_cast<MeshPart&>(dst) = std::move(part);
                              const auto size =
                                  PackedGeometry::space(vertices.size_bytes(), indices.size_bytes(), clusters);
                              checkRoom(size, left);
                              left -= size;
                              packet->geometry.add(vertices, indices, clusters);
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
                              m.coatWeight = image(mat.coatWeight);
                              m.coatRoughness = image(mat.coatRoughness);
                              m.coatNormal = image(mat.coatNormal);
                              m.brush = image(mat.brush);
                              m.refractWeight = image(mat.refractWeight);
                              m.fiberColor = image(mat.fiberColor);
                              m.fiberRoughness = image(mat.fiberRoughness);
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
        packet->geometry.data.shrink_to_fit();
        packet->geometry.seal();
        packet->allocation += align(packet->geometry.data.size(), 65536);
        return {packet, limit - left, &packet->rig};
    } catch (const SourceOnly&) {
        return {};
    } catch (const std::invalid_argument&) {
        // External buffers need the owning session's dependency snapshot.
        return {};
    }
}
} // namespace ifscape::render
