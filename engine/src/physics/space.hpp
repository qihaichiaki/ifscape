#pragma once
#include "physics.hpp"
#include "jolt.hpp"
#include <ifscape/collision3d.hpp>
#include <Jolt/Core/JobSystemSingleThreaded.h>
#include <Jolt/Core/TempAllocator.h>
#include <Jolt/Physics/PhysicsSystem.h>
#include <Jolt/Physics/Collision/ContactListener.h>
#include <Jolt/Physics/Collision/BroadPhase/ObjectVsBroadPhaseLayerFilterMask.h>
#include <Jolt/Physics/Collision/Shape/MeshShape.h>
#include <Jolt/Physics/Constraints/TwoBodyConstraint.h>
#include <unordered_set>

namespace ifscape {
// Every world owns its bodies, queries and fixed-step history. Game hooks
// run outside Update, which uses one synchronous Jolt job system per world.
struct Physics::Space final : JPH::ContactListener {
    struct Geometry {
        std::shared_ptr<const CollisionMesh3D> source;
        JPH::RefConst<JPH::MeshShape> triangles;
        size_t shapes{};
    };
    struct Surface {
        Geometry* geometry{};
        Vec3 scale{1};
        JPH::RefConst<JPH::Shape> shape;
        size_t uses{};
        int triangle(const JPH::SubShapeID& subShape) const;
        SurfaceMix3D sample(int triangle, Vec3 localPoint) const;
    };
    std::map<const CollisionMesh3D*, Geometry> geometry;
    std::map<std::tuple<const CollisionMesh3D*, float, float, float>, Surface> surfaces;
    Surface* acquire(const std::shared_ptr<const CollisionMesh3D>& mesh, Vec3 scale);
    void release(Surface& surface);

    struct Item {
        JPH::Body* handle{};
        const std::string* id{};
        uint64_t instance{};
        Surface* surface{};
        Body3D definition;
        Vec3 lastPosition{0}, lastRotation{0};
        std::optional<ShapeHit3D> trace(const Capsule3D& from, const Capsule3D& to) const;
        static const Item& get(const JPH::Body& body) { return *reinterpret_cast<const Item*>(body.GetUserData()); }
    };
    struct QueryFilter final : JPH::ObjectLayerFilter, JPH::BodyFilter {
        Filter3D filter;
        std::string_view skip;
        explicit QueryFilter(Filter3D f, std::string_view exclude = {}) : filter(f), skip(exclude) {}
        bool ShouldCollide(JPH::ObjectLayer layer) const override {
            return (JPH::ObjectLayerPairFilterMask::sGetGroup(layer) & filter.mask) != 0;
        }
        bool ShouldCollideLocked(const JPH::Body& b) const override {
            const auto& id = *Item::get(b).id;
            return id != filter.ignore && id != skip &&
                   (b.IsSensor() ? filter.mode != QueryMode::solids : filter.mode != QueryMode::sensors);
        }
    };
    struct Sweep;
    std::map<std::string, Item> items;
    size_t sensorCount{};

    struct Constraint {
        JPH::Ref<JPH::TwoBodyConstraint> handle;
        JPH::Vec3 localA, localB, axisA, normalA;
        JPH::Vec3 solverAxis, tangent, bitangent;
        uint64_t instance{};
        std::optional<Vec2> limits;
        std::optional<Joint3D::Motor> motor;
        bool collide{};
    };
    std::map<std::string, Constraint> constraints;
    static uint64_t pairKey(uint32_t, uint32_t);
    struct JointFilter final : JPH::GroupFilter {
        std::unordered_set<uint64_t> excluded;
        bool CanCollide(const JPH::CollisionGroup& a, const JPH::CollisionGroup& b) const override;
    };
    void attach(const World& world);
    void detach(const Constraint& link);
    void prepareReactions();
    void measure(World& world, float seconds);

    JPH::BroadPhaseLayerInterfaceMask layers{2};
    JPH::ObjectVsBroadPhaseLayerFilterMask broadFilter{layers};
    JPH::ObjectLayerPairFilterMask pairs;
    JPH::Ref<JointFilter> joints{new JointFilter};
    JPH::TempAllocatorImplWithMallocFallback scratch{16 * 1024 * 1024};
    JPH::JobSystemSingleThreaded jobs{JPH::cMaxPhysicsJobs};
    JPH::PhysicsSystem system;
    float stepSeconds{dt};
    std::vector<Contact> active;
    std::unordered_set<uint64_t> previousPairs, currentPairs;
    void record(const JPH::Body&, const JPH::Body&, const JPH::ContactManifold&);
    void OnContactAdded(const JPH::Body&, const JPH::Body&, const JPH::ContactManifold&,
                        JPH::ContactSettings&) override;
    void OnContactPersisted(const JPH::Body&, const JPH::Body&, const JPH::ContactManifold&,
                            JPH::ContactSettings&) override;

    Space();
    ~Space() override;
    void remove(Item& item);
    void create(Item& item, const World& world, const Entity& entity, Vec3 center);
    void sync(World& world);
    void simulate(World& world, std::vector<Contact>& contacts);
    std::optional<Hit> raycast(Vec3 start, Vec3 direction, float length, const std::string& ignore,
                               uint16_t mask) const;
};
} // namespace ifscape
