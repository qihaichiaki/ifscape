#include "placements.hpp"
#include "frame_data.hpp"
#include <algorithm>
#include <bit>
#include <cstring>
#include <stdexcept>

namespace ifscape::render {
namespace {
constexpr size_t limit = 1u << 20;
constexpr size_t header = 16, stride = 40;

template <class T> T readValue(const uint8_t* data) {
    static_assert(std::endian::native == std::endian::little);
    T value;
    std::memcpy(&value, data, sizeof(value));
    return value;
}

Vec3 axes(const uint8_t* data, float low, float high, const std::string& path) {
    static_assert(sizeof(Vec3) == 12);
    auto v = readValue<Vec3>(data);
    if (!glm::all(glm::greaterThanEqual(v, Vec3(low))) || !glm::all(glm::lessThanEqual(v, Vec3(high))))
        throw std::runtime_error(path + ": invalid placement transform");
    return v;
}

} // namespace

std::vector<Mat4> Placements::decode(Assets& assets, const std::string& path) {
    const auto source = assets.source(path, header + stride * limit);
    identity = source.identity;
    const auto& raw = source.data;
    if (raw.size() < header || std::memcmp(raw.data(), "IFSCINS1", 8))
        throw std::runtime_error(path + ": unknown .instances format");
    const auto n = readValue<uint32_t>(&raw[8]), batch = readValue<uint32_t>(&raw[12]);
    if (!n || n > limit || batch < 8 || batch > 512 || raw.size() != header + n * stride)
        throw std::runtime_error(path + ": invalid .instances dimensions");
    count = int(n);
    static_assert(sizeof(Mat4) == 64);
    std::vector<Mat4> records;
    records.reserve(n);
    clusters.clear();
    clusters.reserve((n + batch - 1) / batch);
    for (uint32_t first = 0; first < n; first += batch) {
        Vec3 lo(1e7f), hi(-1e7f);
        float scale = 0;
        const auto end = std::min(first + batch, n);
        for (auto i = first; i < end; ++i) {
            const auto* p = raw.data() + header + stride * i;
            const Transform t{axes(p, -1e7f, 1e7f, path), axes(p + 12, -1e6f, 1e6f, path),
                              axes(p + 24, 1e-4f, 1e4f, path)};
            if (p[39] != 255)
                throw std::runtime_error(path + ": placements require opaque tints");
            lo = glm::min(lo, t.position);
            hi = glm::max(hi, t.position);
            scale = std::max({scale, t.scale.x, t.scale.y, t.scale.z});
            // Three affine rows plus the linear tint. Identical TRS and color
            // conversion to a regular entity, done only on asset acquisition.
            auto record = glm::transpose(t.matrix());
            record[3] = Vec4(radiance(Vec3(p[36], p[37], p[38]) / 255.f), 1);
            records.push_back(record);
        }
        clusters.push_back({{(lo + hi) * .5f, (hi - lo) * .5f}, scale, int(first), int(end - first)});
    }
    return records;
}
} // namespace ifscape::render
