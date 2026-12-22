#include "space.hpp"
#include <Jolt/Physics/Collision/Shape/ScaledShape.h>
#include <stdexcept>

namespace ifscape {
namespace {
auto key(const CollisionMesh3D* mesh, Vec3 scale) {
    return std::tuple{mesh, scale.x, scale.y, scale.z};
}
JPH::RefConst<JPH::MeshShape> build(const CollisionMesh3D& mesh) {
    JPH::VertexList points;
    JPH::IndexedTriangleList triangles;
    points.reserve(mesh.vertices.size());
    triangles.reserve(mesh.faces.size());
    for (const auto& v : mesh.vertices)
        points.emplace_back(v.x, v.y, v.z);
    // Jolt reorders faces during tree construction. Keep the source face
    // ID, not a material slot, for terrain weights and procedural surfaces.
    for (uint32_t i = 0; i < mesh.faces.size(); ++i) {
        const auto& face = mesh.faces[i];
        triangles.emplace_back(face.a, face.b, face.c, 0, i);
    }
    JPH::MeshShapeSettings settings(std::move(points), std::move(triangles));
    settings.mPerTriangleUserData = true;
    const auto result = settings.Create();
    if (result.HasError())
        throw std::invalid_argument("Jolt collision mesh: " + std::string(result.GetError().c_str()));
    return static_cast<const JPH::MeshShape*>(result.Get().GetPtr());
}
} // namespace

int Physics::Space::Surface::triangle(const JPH::SubShapeID& subShape) const {
    return int(geometry->triangles->GetTriangleUserData(subShape));
}
SurfaceMix3D Physics::Space::Surface::sample(int triangle, Vec3 localPoint) const {
    return geometry->source->sample(triangle, localPoint / scale);
}
Physics::Space::Surface* Physics::Space::acquire(const std::shared_ptr<const CollisionMesh3D>& mesh, Vec3 scale) {
    const auto k = key(mesh.get(), scale);
    auto it = surfaces.find(k);
    if (it == surfaces.end()) {
        auto g = geometry.find(mesh.get());
        if (g == geometry.end())
            g = geometry.emplace(mesh.get(), Geometry{mesh, build(*mesh)}).first;
        // One native BVH per source even under reflections. ScaledShape
        // handles the handedness change for both queries and simulation.
        auto& data = g->second;
        JPH::RefConst<JPH::Shape> shape = data.triangles.GetPtr();
        if (scale != Vec3(1))
            shape = new JPH::ScaledShape(data.triangles, jolt::toJolt(scale));
        it = surfaces.emplace(k, Surface{&data, scale, shape}).first;
        ++data.shapes;
    }
    ++it->second.uses;
    return &it->second;
}
void Physics::Space::release(Surface& surface) {
    if (--surface.uses)
        return;
    auto* data = surface.geometry;
    const auto* mesh = data->source.get();
    surfaces.erase(key(mesh, surface.scale));
    if (!--data->shapes)
        geometry.erase(mesh);
}
} // namespace ifscape
