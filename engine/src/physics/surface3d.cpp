#include "space.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
int reflection(Vec3 scale) {
    return int(scale.x < 0) | (int(scale.y < 0) << 1) | (int(scale.z < 0) << 2);
}
auto key(const CollisionMesh3D* mesh, Vec3 scale) {
    return std::tuple{mesh, scale.x, scale.y, scale.z};
}
rp::TriangleMesh* build(rp::PhysicsCommon& common, const CollisionMesh3D& mesh, Vec3 scale) {
    // A negative AABB scale in the backend can invert a minimum/maximum.
    // Bake just the reflection into the source and keep winding consistent.
    const bool mirrored = (scale.x < 0) ^ (scale.y < 0) ^ (scale.z < 0);
    std::vector<Vec3> vertices(mesh.vertices.size());
    const auto sign = glm::sign(scale);
    std::transform(mesh.vertices.begin(), mesh.vertices.end(), vertices.begin(), [&](Vec3 v) { return v * sign; });
    std::vector<Vec3> normals(vertices.size(), Vec3(0));
    std::vector<uint32_t> indices;
    indices.reserve(mesh.faces.size() * 3);
    for (auto face : mesh.faces) {
        if (mirrored)
            std::swap(face.b, face.c);
        const auto a = vertices[face.a], b = vertices[face.b], c = vertices[face.c];
        const auto normal = glm::normalize(glm::cross(b - a, c - a));
        for (const auto k : {face.a, face.b, face.c}) {
            indices.push_back(k);
            normals[k] += normal;
        }
    }
    // Closed double-sided surfaces can have coincident faces of opposite
    // winding. Never pass a zero normal to the backend's smoothing code.
    for (auto& normal : normals)
        normal = glm::length(normal) > 1.e-6f ? glm::normalize(normal) : Vec3(0);
    for (size_t i = 0; i < indices.size(); i += 3) {
        const auto a = indices[i], b = indices[i + 1], c = indices[i + 2];
        for (const auto k : {a, b, c})
            if (normals[k] == Vec3(0))
                normals[k] = glm::normalize(glm::cross(vertices[b] - vertices[a], vertices[c] - vertices[a]));
    }
    using Array = rp::TriangleVertexArray;
    Array array(uint32_t(vertices.size()), vertices.data(), sizeof(Vec3), normals.data(), sizeof(Vec3),
                uint32_t(mesh.faces.size()), indices.data(), sizeof(uint32_t) * 3,
                Array::VertexDataType::VERTEX_FLOAT_TYPE, Array::NormalDataType::NORMAL_FLOAT_TYPE,
                Array::IndexDataType::INDEX_INTEGER_TYPE);
    std::vector<rp::Message> messages;
    auto* tree = common.createTriangleMesh(array, messages);
    if (!tree || tree->getNbTriangles() != mesh.faces.size()) {
        if (tree)
            common.destroyTriangleMesh(tree);
        throw std::invalid_argument(messages.empty() ? "invalid triangle mesh" : messages.front().text);
    }
    return tree;
}
} // namespace

Physics::Space::Surface* Physics::Space::acquire(const std::shared_ptr<const CollisionMesh3D>& mesh, Vec3 scale) {
    const auto k = key(mesh.get(), scale);
    auto it = surfaces.find(k);
    if (it == surfaces.end()) {
        const auto source = std::pair{mesh.get(), reflection(scale)};
        auto [g, inserted] = geometry.try_emplace(source);
        auto& data = g->second;
        if (inserted) {
            data.source = mesh;
            try {
                data.triangles = build(common, *mesh, scale);
            } catch (...) {
                geometry.erase(g);
                throw;
            }
        }
        const Vec3 s = glm::abs(scale);
        auto* shape = common.createConcaveMeshShape(data.triangles, {s.x, s.y, s.z});
        shape->setRaycastTestType(rp::TriangleRaycastSide::FRONT_AND_BACK);
        ++data.shapes;
        it = surfaces.emplace(k, Surface{&data, scale, shape, 0}).first;
    }
    ++it->second.uses;
    return &it->second;
}
void Physics::Space::release(Surface& surface) {
    if (--surface.uses)
        return;
    auto* data = surface.geometry;
    const auto* mesh = data->source.get();
    const auto scale = surface.scale;
    common.destroyConcaveMeshShape(surface.shape);
    surfaces.erase(key(mesh, scale));
    if (!--data->shapes) {
        common.destroyTriangleMesh(data->triangles);
        geometry.erase({mesh, reflection(scale)});
    }
}
} // namespace ifscape
