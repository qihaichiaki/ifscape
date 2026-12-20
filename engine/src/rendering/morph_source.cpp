#include "mesh_source.hpp"
#include "animation/document.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace ifscape::render {
namespace {
enum Field { Position, Normal, Tangent };
constexpr int widths[] = {3, 3, 4};

int fieldOf(cgltf_attribute_type type) {
    if (type == cgltf_attribute_type_position)
        return Position;
    if (type == cgltf_attribute_type_normal)
        return Normal;
    if (type == cgltf_attribute_type_tangent)
        return Tangent;
    throw std::runtime_error("morph deltas require POSITION, NORMAL or TANGENT");
}

void readChannel(MorphGeometry::Target& target, int field, const cgltf_accessor& data, size_t count,
                 std::span<const uint32_t> sourceRows) {
    if (data.type != cgltf_type_vec3 || data.component_type != cgltf_component_type_r_32f || data.normalized ||
        (sourceRows.empty() && data.count != count))
        throw std::runtime_error("morph deltas need one float VEC3 per vertex");
    std::vector<float> values(3 * data.count);
    animation::unpackFloats(data, values);
    if (!sourceRows.empty()) {
        std::vector<float> split(3 * count);
        for (size_t i = 0; i < count; ++i) {
            if (sourceRows[i] >= data.count)
                throw std::runtime_error("morph delta outside accessor");
            std::copy_n(values.data() + 3 * size_t(sourceRows[i]), 3, split.data() + 3 * i);
        }
        values.swap(split);
    }
    size_t changed = 0;
    Vec3 lo(std::numeric_limits<float>::max()), hi(-lo);
    for (size_t i = 0; i < count; ++i) {
        const auto d = glm::make_vec3(values.data() + 3 * i);
        if (d != Vec3(0))
            ++changed;
        if (field == Position) {
            lo = glm::min(lo, d);
            hi = glm::max(hi, d);
        }
    }
    if (!changed)
        return;
    if (field == Position)
        target.offset = {.5f * lo + .5f * hi, .5f * hi - .5f * lo};
    auto& channel = target.channels.emplace_back();
    channel.field = field;
    // Local expressions usually affect very few vertices. Store a sparse
    // index only while it saves space versus dense triples.
    if (changed * 4 >= count * 3) {
        channel.delta = std::move(values);
        return;
    }
    channel.sparse.reserve(changed);
    channel.delta.reserve(changed * 3);
    for (size_t i = 0; i < count; ++i) {
        const auto d = values.data() + 3 * i;
        if (d[0] == 0 && d[1] == 0 && d[2] == 0)
            continue;
        channel.sparse.push_back(uint32_t(i));
        channel.delta.insert(channel.delta.end(), d, d + 3);
    }
}

void write3(float* dst, Vec3 v) {
    dst[0] = v.x;
    dst[1] = v.y;
    dst[2] = v.z;
}
} // namespace

void loadMorph(MeshPart& dst, const cgltf_primitive& primitive, std::span<const MeshVertex> vertices,
               std::span<const uint32_t> sourceRows) {
    MorphGeometry shape;
    shape.flatNormals = !cgltf_find_accessor(&primitive, cgltf_attribute_type_normal, 0);
    shape.targets.resize(primitive.targets_count);
    std::array<bool, 3> changed{};
    for (size_t i = 0; i < primitive.targets_count; ++i) {
        const auto& t = primitive.targets[i];
        std::array<bool, 3> seen{};
        for (size_t j = 0; j < t.attributes_count; ++j) {
            const auto& attr = t.attributes[j];
            const auto field = fieldOf(attr.type);
            if (seen[field] || attr.index != 0 || !cgltf_find_accessor(&primitive, attr.type, 0))
                throw std::runtime_error("duplicate morph attribute or missing base attribute");
            seen[field] = true;
            if (!(shape.flatNormals && field == Tangent))
                readChannel(shape.targets[i], field, *attr.data, vertices.size(), sourceRows);
        }
        for (const auto& channel : shape.targets[i].channels)
            changed[channel.field] = true;
    }
    if (changed[Position] && shape.flatNormals)
        changed[Normal] = true;
    for (int i = 0; i < 3; ++i)
        if (changed[i]) {
            shape.column[i] = shape.stride;
            shape.stride += widths[i];
        }
    if (!shape.stride)
        return;
    shape.base.reserve(vertices.size() * shape.stride);
    for (const auto& v : vertices) {
        const float* fields[] = {glm::value_ptr(v.position), glm::value_ptr(v.normal), glm::value_ptr(v.tangent)};
        for (int i = 0; i < 3; ++i)
            if (changed[i])
                shape.base.insert(shape.base.end(), fields[i], fields[i] + widths[i]);
    }
    dst.morph = std::make_unique<MorphGeometry>(std::move(shape));
}

size_t MorphGeometry::bytes() const {
    auto size = base.capacity() * sizeof(float);
    for (const auto& t : targets)
        for (const auto& c : t.channels)
            size += c.delta.capacity() * sizeof(float) + c.sparse.capacity() * sizeof(uint32_t);
    return size;
}

void MorphGeometry::bake(std::span<const float> weights, std::vector<float>& out) const {
    out.assign(base.begin(), base.end());
    for (size_t i = 0; i < targets.size(); ++i) {
        const auto w = weights[i];
        if (w == 0.f)
            continue;
        for (const auto& channel : targets[i].channels) {
            float* dst = out.data() + column[channel.field];
            const float* delta = channel.delta.data();
            const auto n = channel.delta.size() / 3;
            for (size_t j = 0; j < n; ++j, delta += 3) {
                float* v = dst + stride * (channel.sparse.empty() ? j : channel.sparse[j]);
                v[0] += delta[0] * w;
                v[1] += delta[1] * w;
                v[2] += delta[2] * w;
            }
        }
    }
    if (flatNormals) {
        for (size_t i = 0; i < out.size(); i += 3 * stride) {
            auto* corner = out.data() + i;
            const Vec3 a = glm::make_vec3(corner + column[Position]);
            const Vec3 b = glm::make_vec3(corner + stride + column[Position]);
            const Vec3 c = glm::make_vec3(corner + 2 * stride + column[Position]);
            const auto normal = glm::cross(b - a, c - a);
            for (int j = 0; j < 3; ++j)
                write3(corner + j * stride + column[Normal], normal);
        }
    }
    // Preserve tangent handedness (the fourth component). Fall back to
    // the bind direction if two opposing shapes cancel one another.
    for (int field : {Normal, Tangent})
        if (column[field] >= 0)
            for (size_t j = column[field]; j < out.size(); j += stride) {
                auto* v = out.data() + j;
                const float length = glm::length(glm::make_vec3(v));
                if (length > 1e-8f && std::isfinite(length))
                    write3(v, glm::make_vec3(v) / length);
                else
                    std::copy_n(base.data() + j, 3, v);
            }
}

} // namespace ifscape::render
