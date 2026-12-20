#include <ifscape/collision3d.hpp>
#include "animation/document.hpp"
#include "terrain.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>
#include <unordered_map>

namespace ifscape {
namespace {
// The budget is per source, not per instance. Keep the same limit as Recast.
constexpr size_t maxFaces = 262144;
void check(bool value, const char* message) {
    if (!value)
        throw std::invalid_argument(message);
}
struct PointHash {
    size_t operator()(Vec3 value) const {
        const auto h = std::hash<float>{};
        return (h(value.x) * 31 + h(value.y)) * 31 + h(value.z);
    }
};
float square(Vec3 v) {
    return glm::dot(v, v);
}

// Weld exact duplicates (UV seams and material boundaries are common in glTF).
// Compact unused indices before handing the array to the dynamics backend.
// Discard numerically empty faces here so navigation, physics and material
// lookup all refer to the same dense set of triangles.
std::shared_ptr<const CollisionMesh3D> prepare(CollisionMesh3D mesh) {
    check(!mesh.faces.empty() && mesh.faces.size() <= maxFaces && mesh.vertices.size() <= maxFaces * 3,
          "expected 1..262144 triangles and at most 786432 vertices");
    Vec3 extent(0);
    for (const auto vertex : mesh.vertices) {
        check(glm::all(glm::lessThanEqual(glm::abs(vertex), Vec3(100000.f))), "invalid mesh collider vertex");
        extent = glm::max(extent, glm::abs(vertex));
    }
    const auto epsilon = std::max(1.e-9f, 3 * (extent.x + extent.y + extent.z) * std::numeric_limits<float>::epsilon());
    const auto minimum = epsilon * epsilon;
    std::unordered_map<Vec3, uint32_t, PointHash> weld;
    weld.reserve(mesh.vertices.size());
    std::vector<Vec3> vertices;
    vertices.reserve(mesh.vertices.size());
    const auto vertex = [&](Vec3 v) {
        const auto [it, inserted] = weld.try_emplace(v, uint32_t(vertices.size()));
        if (inserted)
            vertices.push_back(v);
        return it->second;
    };
    mesh.discarded = 0;
    size_t count = 0;
    for (const auto face : mesh.faces) {
        check(std::max({face.a, face.b, face.c}) < mesh.vertices.size(), "mesh collider index out of bounds");
        check(face.material < mesh.materials.size() || (mesh.materials.empty() && face.material == 0),
              "mesh collider material index out of bounds");
        const auto a = mesh.vertices[face.a], b = mesh.vertices[face.b], c = mesh.vertices[face.c];
        if (std::min({square(a - b), square(b - c), square(c - a), square(glm::cross(b - a, c - a))}) < minimum) {
            ++mesh.discarded;
            continue;
        }
        mesh.faces[count++] = {vertex(a), vertex(b), vertex(c), face.material};
    }
    check(count != 0, "mesh collider has no non-degenerate triangles");
    mesh.faces.resize(count);
    mesh.vertices = std::move(vertices);
    return std::make_shared<const CollisionMesh3D>(std::move(mesh));
}

std::shared_ptr<const CollisionMesh3D> readMesh(Assets& assets, const std::string& name, const NodeRules3D& rules) {
    const auto data = animation::openDocument(assets, name);
    animation::NodeLayout layout;
    animation::loadLayout(layout, *data);
    std::vector<uint8_t> mask;
    layout.select(rules, mask, name);
    CollisionMesh3D mesh;
    mesh.materials.emplace_back();
    for (size_t i = 0; i < data->materials_count; ++i) {
        const auto* label = data->materials[i].name;
        mesh.materials.emplace_back(label ? label : "");
    }
    for (size_t i = 0; i < data->nodes_count; ++i) {
        const auto& node = data->nodes[i];
        if (!node.mesh || layout.parents[i] == -2 || (!mask.empty() && !mask[i]))
            continue;
        check(!node.skin && !node.has_mesh_gpu_instancing,
              "mesh collider needs baked static geometry without skin or GPU instancing");
        Mat4 matrix;
        cgltf_node_transform_world(&node, glm::value_ptr(matrix));
        const bool reverse = glm::determinant(glm::mat3(matrix)) < 0;
        for (size_t j = 0; j < node.mesh->primitives_count; ++j) {
            const auto& part = node.mesh->primitives[j];
            check(part.type == cgltf_primitive_type_triangles && !part.has_draco_mesh_compression &&
                      !part.targets_count,
                  "mesh collider needs uncompressed triangles without morph targets");
            const auto* position = cgltf_find_accessor(&part, cgltf_attribute_type_position, 0);
            check(position && position->type == cgltf_type_vec3 && position->count > 0 &&
                      position->count <= maxFaces * 3 - mesh.vertices.size(),
                  "invalid or oversized collision POSITION");
            const auto* indices = part.indices;
            const size_t count = indices ? indices->count : position->count;
            check(count && count % 3 == 0 && count / 3 <= maxFaces - mesh.faces.size() &&
                      (!indices || !indices->is_sparse),
                  "invalid or oversized mesh collider indices");
            const auto base = uint32_t(mesh.vertices.size());
            std::vector<float> coords(position->count * 3);
            animation::unpackFloats(*position, coords);
            for (size_t k = 0; k < coords.size(); k += 3)
                mesh.vertices.emplace_back(matrix * Vec4(coords[k], coords[k + 1], coords[k + 2], 1));
            const auto index = [&](size_t k) {
                const auto n = indices ? cgltf_accessor_read_index(indices, k) : k;
                check(n < position->count, "collision primitive index out of bounds");
                return base + uint32_t(n);
            };
            const auto material = part.material ? uint32_t(cgltf_material_index(data.get(), part.material)) + 1 : 0;
            if (part.material && part.material->extras.data)
                bindTerrain(mesh, *part.material, material, matrix, coords);
            for (size_t k = 0; k < count; k += 3)
                mesh.faces.push_back({index(k), index(k + (reverse ? 2 : 1)), index(k + (reverse ? 1 : 2)), material});
        }
    }
    return prepare(std::move(mesh));
}
} // namespace

void World::defineCollisionMesh(std::string name, CollisionMesh3D geometry) {
    check(name.size() > 1 && name.front() == '@', "generated collision models need an @name");
    collisionMeshes_[std::move(name)].insert_or_assign(NodeRules3D::Values{}, prepare(std::move(geometry)));
}
const std::shared_ptr<const CollisionMesh3D>& World::collisionMesh(const Entity& e) const {
    check(e.body3d && e.body3d->shape == "mesh", "expected a mesh collider");
    const auto& body = *e.body3d;
    const bool inherited = body.model.empty() && e.mesh;
    const auto& file = inherited ? e.mesh->model : body.model;
    const auto& rules = inherited && body.nodes.empty() ? e.mesh->nodes : body.nodes;
    auto it = collisionMeshes_.find(file);
    if (it != collisionMeshes_.end()) {
        const auto found = it->second.find(rules.values());
        if (found != it->second.end())
            return found->second;
    }
    try {
        check(!file.empty() && !file.starts_with("@"), "undefined collision mesh");
        auto media = media_.lock();
        check(bool(media), "file-backed collision mesh requires a mounted scene");
        auto source = readMesh(*media, file, rules);
        return collisionMeshes_[file].emplace(rules.values(), std::move(source)).first->second;
    } catch (const std::exception& error) {
        throw std::runtime_error(e.id + ": " + file + ": " + error.what());
    }
}
} // namespace ifscape
