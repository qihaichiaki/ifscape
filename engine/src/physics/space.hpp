#pragma once
#include "physics.hpp"
#include <reactphysics3d/reactphysics3d.h>

namespace ifscape {
namespace rp = reactphysics3d;
struct Physics::Space : rp::EventListener {
    struct Item {
        rp::RigidBody* handle{};
        uint64_t instance{};
        rp::CollisionShape* shape{};
        Body3D definition;
        Vec3 lastPosition{0}, lastRotation{0};
    };
    std::map<std::string,Item> items;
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
    std::optional<Hit> raycast(Vec3 start,Vec3 direction,float length,const std::string& ignore) const;
};
} // namespace ifscape
