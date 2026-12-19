#pragma once
#include "physics.hpp"
#include <reactphysics3d/reactphysics3d.h>
#include <reactphysics3d/collision/broadphase/DynamicAABBTree.h>
#include <reactphysics3d/memory/DefaultAllocator.h>

namespace ifscape {
namespace rp = reactphysics3d;
struct Physics::Space : rp::EventListener {
    struct Item {
        rp::RigidBody* handle{};
        uint64_t instance{};
        rp::CollisionShape* shape{};
        Body3D definition;
        Vec3 lastPosition{0}, lastRotation{0};
        int probeNode=-1;
    };
    // RP3D's world exposes ray queries but no arbitrary swept-volume query.
    // Reuse its dynamic tree, allocated only in scenes that request casts.
    struct ProbeIndex {
        rp::DefaultAllocator allocator;
        rp::DynamicAABBTree tree{allocator,.04f};
    };
    std::unique_ptr<ProbeIndex> probes;
    void updateProbe(Item& item);
    ProbeIndex& probeIndex();
    std::map<std::string,Item> items;
    size_t sensorCount{};
    rp::PhysicsCommon common;
    rp::PhysicsWorld* backend;
    std::vector<Contact> active;
    Space();
    ~Space() override;
    void onContact(const rp::CollisionCallback::CallbackData& data) override;
    void onTrigger(const rp::OverlapCallback::CallbackData& data) override;
    void remove(Item& item);
    void sync(World& world);
    void simulate(World& world,std::vector<Contact>& contacts);
    std::optional<Hit> raycast(Vec3 start,Vec3 direction,float length,const std::string& ignore,uint16_t mask) const;
};
} // namespace ifscape
