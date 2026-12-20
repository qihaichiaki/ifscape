#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {
struct TerrainSurface3D;

// Local-space, static, indexed surface. Counter-clockwise triangles face out.
// Queries are two-sided. The winding determines which faces are walkable.
struct CollisionMesh3D {
    struct Face {
        uint32_t a, b, c, material = 0;
    };
    std::vector<Vec3> vertices;
    std::vector<Face> faces;
    std::vector<std::string> materials;
    size_t discarded = 0;
    std::shared_ptr<const TerrainSurface3D> terrain;
    SurfaceMix3D sample(size_t triangle, Vec3 localPoint) const;
    std::string_view material(size_t triangle) const {
        return materials.empty() ? std::string_view{} : materials.at(faces.at(triangle).material);
    }
};

// A positive radius and two world-space endpoints of the inner line segment.
// Equal endpoints give a sphere. The standing helper takes the total height.
struct Capsule3D {
    Vec3 a{0}, b{0};
    float radius = .25f;
    static Capsule3D sphere(Vec3 center,float radius) { return {center,center,radius}; }
    static Capsule3D standing(Vec3 feet,float radius,float height);
};

// A continuous test between two changing capsules, independent of the
// physics world. Interpolate both endpoints and the radius linearly.
struct Impact3D {
    Vec3 point{0}, normal{0}; // surface of second capsule, outward toward first
    float fraction{}, depth{}; // time in [0,1], penetration only at time 0
};
std::optional<Impact3D> contact3D(const Capsule3D& a0,const Capsule3D& a1,
                                  const Capsule3D& b0,const Capsule3D& b1);

enum class QueryMode { solids, sensors, all };
struct Filter3D {
    std::string_view ignore;
    uint16_t mask = 0xffff;
    QueryMode mode = QueryMode::solids;
};
struct ShapeHit3D {
    std::string id;
    Vec3 point{0}, normal{0}; // surface of the target, outward toward the moving shape
    float distance{}, depth{}; // distance travelled, or penetration at the starting pose
    bool sensor{};
    float fraction{}; // first time of impact over this motion
    int triangle = -1; // index in the collision mesh, -1 for primitives
    std::string material;
    SurfaceMix3D surface;
};

class Physics;
// A lightweight view of the last synchronized physics step. Do not retain it
// across scene changes. The displacement is a world vector, not a velocity.
class Collision3D {
public:
    explicit Collision3D(const Physics& physics): physics_(physics) {}
    std::optional<ShapeHit3D> sweep(const Capsule3D&,Vec3 displacement,Filter3D filter = {}) const;
    std::vector<ShapeHit3D> sweepAll(const Capsule3D&,Vec3 displacement,Filter3D filter = {}) const;
    // Trace independently moving endpoints against stationary scene shapes.
    // Includes initial contact. Distance measures midpoint travel, so sort
    // by fraction when combining with freely moving targets.
    std::optional<ShapeHit3D> trace(const Capsule3D& from,const Capsule3D& to,Filter3D filter = {}) const;
    std::vector<ShapeHit3D> traceAll(const Capsule3D& from,const Capsule3D& to,Filter3D filter = {}) const;
    std::vector<ShapeHit3D> overlap(const Capsule3D& shape,Filter3D filter = {}) const {
        return sweepAll(shape,Vec3(0),filter);
    }
private:
    friend struct Character3D;
    friend class ParticleContacts;
    const Physics& physics_;
    std::optional<ShapeHit3D> collect(const Capsule3D&,Vec3,Filter3D,std::vector<ShapeHit3D>*,
                                      std::string_view skip = {},const Capsule3D* end = nullptr) const;
    struct Support {
        Vec3 center;
        glm::mat3 rotation;
        uint64_t instance;
    };
    std::optional<Support> support(const std::string& id) const;
};
} // namespace ifscape
