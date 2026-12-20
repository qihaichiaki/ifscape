#include "instances.hpp"
#include "lighting.hpp"
#include "stage.hpp"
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

Vec3 extent(const Mat4& m, Vec3 half) {
    return glm::abs(Vec3(m[0])) * half.x + glm::abs(Vec3(m[1])) * half.y + glm::abs(Vec3(m[2])) * half.z;
}
} // namespace

PlacementBuffer::PlacementBuffer(Assets& assets, const std::string& path) {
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
    glBindBuffer(GL_ARRAY_BUFFER, data.id());
    glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(bytes()), records.data(), GL_STATIC_DRAW);
    checkGL("placement stream");
}

void PlacementLayout::bind(const Primitive& p, const PlacementBuffer& stream, int first) {
    if (!vao_) {
        vao_.emplace();
        geometry_ = 0;
        glBindVertexArray(vao_->id());
        for (GLuint i = 7; i < 11; ++i) {
            glEnableVertexAttribArray(i);
            glVertexAttribDivisor(i, 1);
        }
    } else
        glBindVertexArray(vao_->id());
    if (geometry_ != p.drawOrder) {
        glBindBuffer(GL_ARRAY_BUFFER, p.vertexBuffer.id());
        glBindBuffer(GL_ELEMENT_ARRAY_BUFFER, p.indexBuffer.id());
        p.attributes();
        geometry_ = p.drawOrder;
    }
    glBindBuffer(GL_ARRAY_BUFFER, stream.data.id());
    for (GLuint i = 0; i < 4; ++i) {
        const auto offset = size_t(first) * sizeof(Mat4) + i * sizeof(Vec4);
        glVertexAttribPointer(i + 7, 4, GL_FLOAT, GL_FALSE, sizeof(Mat4), reinterpret_cast<const void*>(offset));
    }
}

const PlacementBuffer& Stage::placements(const std::string& file) {
    return placements_.try_emplace(file, assets_, file).first->second;
}
void Stage::place(const PlacementBuffer& stream, Item item, const Mat4& root, const Mat4& node, bool far) {
    const auto& m = *item.mesh;
    const auto& p = *item.geometry;
    if (p.skin >= 0 || p.morph || item.transparent)
        throw std::invalid_argument(m.instances + ": use rigid OPAQUE or MASK geometry without morph targets");
    item.stream = &stream;
    item.node = &node;
    item.transform = root;
    // Bounding sphere in pivot space, valid for any local rotation and
    // positive nonuniform scaling. Apply the root only after expanding.
    const float radius = glm::length(glm::abs(Vec3(node * Vec4(p.box.center, 1))) + extent(node, p.box.half));
    const float start = far ? m.lodDistance : 0;
    const float end = !far && !m.lodModel.empty() ? m.lodDistance : m.cullDistance;
    const float enter = std::min(start, m.fadeDistance);
    const float leave = std::min(std::max(end - start, 0.f), m.fadeDistance);
    for (const auto& cluster : stream.clusters) {
        item.first = cluster.first;
        item.count = cluster.count;
        item.box = cluster.pivots;
        if (start > 0 || end > 0) {
            const float d = glm::length(Vec3(root * Vec4(item.box.center, 1)) - viewer_);
            const float r = glm::length(extent(root, item.box.half)) + .00001f * (d + 1);
            if ((end > 0 && d - r >= end) || d + r < start - enter) {
                if (end > 0 && end == m.cullDistance && d - r >= end)
                    culled_ += item.count;
                continue;
            }
            // Only straddling clusters evaluate the exact per-pivot distance
            // on the GPU. Other batches can reuse stable shadow depth.
            item.band = (start > 0 && d - r < start) || (end > 0 && d + r >= end - leave)
                            ? Vec4(start, end, enter, leave)
                            : Vec4(0);
        }
        item.box.half += Vec3(radius * cluster.maxScale);
        if (far)
            reduced_ += item.count;
        items_.push_back(item);
    }
}

void Stage::describePlacements(Json& result) const {
    if (placements_.empty())
        return;
    size_t total = 0, groups = 0, bytes = 0;
    for (const auto& [file, stream] : placements_) {
        total += stream.count;
        groups += stream.clusters.size();
        bytes += stream.bytes();
    }
    result["placements"] = {{"streams", placements_.size()},
                            {"count", total},
                            {"clusters", groups},
                            {"gpuBytes", bytes},
                            {"draws", placementDraws_},
                            {"submitted", placementCount_}};
}
} // namespace ifscape::render
