#include "space.hpp"
#include "rotation3d.hpp"
#include <glm/gtc/quaternion.hpp>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
rp::Vector3 rv(Vec3 v) { return {v.x,v.y,v.z}; }
Vec3 gv(const rp::Vector3& v) { return {v.x,v.y,v.z}; }
rp::Transform pose(Vec3 center, Vec3 rotation) {
    const glm::quat q(glm::radians(rotation));
    return {rv(center),rp::Quaternion(q.x,q.y,q.z,q.w)};
}
const std::string& id(rp::Body* b) { return *static_cast<const std::string*>(b->getUserData()); }
Vec3 velocityAt(const rp::Body* object, Vec3 point) {
    const auto& body = *static_cast<const rp::RigidBody*>(object);
    const Vec3 center = gv(body.getWorldPoint(body.getLocalCenterOfMass()));
    return gv(body.getLinearVelocity()) + glm::cross(gv(body.getAngularVelocity()), point - center);
}
bool changed(const Body3D& a,const Body3D& b) {
    return a.type!=b.type || a.shape!=b.shape || a.size!=b.size || a.sensor!=b.sensor ||
           a.density!=b.density || a.friction!=b.friction || a.restitution!=b.restitution ||
           a.lockRotation!=b.lockRotation || a.category!=b.category || a.mask!=b.mask;
}
struct Nearest : rp::RaycastCallback {
    std::string ignore;
    float length = 0;
    std::optional<Hit> result;
    rp::decimal notifyRaycastHit(const rp::RaycastInfo& hit) override {
        if (hit.collider->getIsTrigger() || id(hit.body)==ignore) return -1;
        const float distance = hit.hitFraction*length;
        if (!result || distance < result->distance || (distance == result->distance && id(hit.body) < result->id)) {
            result = Hit{id(hit.body),gv(hit.worldPoint),gv(hit.worldNormal),distance};
            if (hit.triangleIndex >= 0 && hit.collider->getUserData()) {
                result->triangle = hit.triangleIndex;
                result->material =
                    static_cast<const CollisionMesh3D*>(hit.collider->getUserData())->material(hit.triangleIndex);
            }
        }
        return result->distance/length;
    }
};
} // namespace

Physics::Space::Space() {
    rp::PhysicsWorld::WorldSettings config;
    config.isSleepingEnabled = false; // persistent contacts stay observable every tick
    backend = common.createPhysicsWorld(config);
    backend->setEventListener(this);
}
Physics::Space::~Space() {
    backend->setEventListener(nullptr);
    for (auto& [name, link] : constraints)
        backend->destroyJoint(link.handle);
    for (auto& [name,item] : items) remove(item);
    common.destroyPhysicsWorld(backend);
}
void Physics::Space::remove(Item& item) {
    if (item.definition.sensor) --sensorCount;
    if (item.probeNode>=0) probes->tree.removeObject(item.probeNode);
    backend->destroyRigidBody(item.handle);
    if (item.surface)
        release(*item.surface);
    else if (item.definition.shape == "sphere")
        common.destroySphereShape(static_cast<rp::SphereShape*>(item.shape));
    else if (item.definition.shape=="capsule") common.destroyCapsuleShape(static_cast<rp::CapsuleShape*>(item.shape));
    else common.destroyBoxShape(static_cast<rp::BoxShape*>(item.shape));
}
void Physics::Space::updateProbe(Item& item) {
    if (!probes) return;
    const auto bounds=item.handle->getAABB();
    if (item.probeNode<0) item.probeNode=probes->tree.addObject(bounds,&item);
    else probes->tree.updateObject(item.probeNode,bounds);
}
Physics::Space::ProbeIndex& Physics::Space::probeIndex() {
    if (!probes) {
        probes=std::make_unique<ProbeIndex>();
        for (auto& [name,item]:items) updateProbe(item);
    }
    return *probes;
}
void Physics::Space::onContact(const rp::CollisionCallback::CallbackData& data) {
    for (uint32_t i=0;i<data.getNbContactPairs();++i) {
        auto c = data.getContactPair(i);
        using Event = rp::CollisionCallback::ContactPair::EventType;
        if (c.getEventType() == Event::ContactExit)
            continue;
        auto& hit = active.emplace_back();
        hit.a = id(c.getBody1());
        hit.b = id(c.getBody2());
        hit.spatial = true;
        hit.began = c.getEventType() == Event::ContactStart;
        hit.points = c.getNbContactPoints();
        for (uint32_t k = 0; k < hit.points; ++k) {
            const auto point = c.getContactPoint(k);
            if (k && point.getPenetrationDepth() <= hit.depth)
                continue;
            hit.depth = point.getPenetrationDepth();
            hit.normal = gv(point.getWorldNormal());
            const auto a = gv(c.getCollider1()->getLocalToWorldTransform() * point.getLocalPointOnCollider1());
            const auto b = gv(c.getCollider2()->getLocalToWorldTransform() * point.getLocalPointOnCollider2());
            hit.point = (a + b) * .5f;
        }
        if (hit.points) {
            // The native callback precedes the constraint solver. Include
            // angular surface velocity at the contact, not just COM speed.
            const auto v = velocityAt(c.getBody1(), hit.point) - velocityAt(c.getBody2(), hit.point);
            const auto closing = glm::dot(v, hit.normal);
            hit.closingSpeed = std::max(0.f, closing);
            hit.slidingSpeed = glm::length(v - closing * hit.normal);
        }
    }
}
void Physics::Space::onTrigger(const rp::OverlapCallback::CallbackData& data) {
    for (uint32_t i=0;i<data.getNbOverlappingPairs();++i) {
        auto c = data.getOverlappingPair(i);
        using Event = rp::OverlapCallback::OverlapPair::EventType;
        if (c.getEventType() != Event::OverlapExit)
            active.push_back({id(c.getBody1()), id(c.getBody2()), true, true, c.getEventType() == Event::OverlapStart});
    }
}
void Physics::Space::sync(World& world) {
    backend->setGravity(rv(world.gravity3d));
    backend->setNbIterationsVelocitySolver(world.solver3d.velocityIterations);
    backend->setNbIterationsPositionSolver(world.solver3d.positionIterations);
    const auto stale = [&](const std::string& name, const Item& item) {
        auto* e = world.find(name);
        const auto* surface = item.surface;
        return !e || e->instance != item.instance || !e->body3d || changed(item.definition, *e->body3d) ||
               (surface && (surface->scale != e->scale || surface->geometry->source != world.collisionMesh(*e)));
    };
    // RP3D also deletes constraints when removing a body. Drop our own
    // handles first, even if the same entity name is reused immediately.
    std::erase_if(constraints, [&](const auto& pair) {
        const auto it = world.joints3D().find(pair.first);
        if (it != world.joints3D().end()) {
            const auto& joint = it->second;
            if (joint.enabled && joint.state.instance == pair.second.instance &&
                id(pair.second.handle->getBody1()) == joint.a && id(pair.second.handle->getBody2()) == joint.b &&
                !stale(joint.a, items.at(joint.a)) && !stale(joint.b, items.at(joint.b)))
                return false;
        }
        backend->destroyJoint(pair.second.handle);
        return true;
    });
    for (auto it=items.begin(); it!=items.end();) {
        if (stale(it->first, it->second)) {
            remove(it->second);
            it = items.erase(it);
        } else
            ++it;
    }
    for (const auto& [name,e] : world.entities()) {
        if (!e.body3d) continue;
        const auto& b = *e.body3d;
        auto [it,created] = items.try_emplace(name);
        auto& item = it->second;
        const Vec3 center = e.position+b.displacement(e.rotation);
        if (created) {
            if (b.shape == "mesh") {
                try {
                    item.surface = acquire(world.collisionMesh(e), e.scale);
                } catch (...) {
                    items.erase(it);
                    throw;
                }
            }
            item.instance=e.instance;
            item.definition = b;
            if (b.sensor) ++sensorCount;
            auto* body = item.handle = backend->createRigidBody(pose(center,e.rotation));
            body->setUserData(const_cast<std::string*>(&it->first));
            body->setType(b.type=="dynamic" ? rp::BodyType::DYNAMIC :
                          b.type=="kinematic" ? rp::BodyType::KINEMATIC : rp::BodyType::STATIC);
            if (item.surface)
                item.shape = item.surface->shape;
            else if (b.shape == "sphere")
                item.shape = common.createSphereShape(b.size.x * .5f);
            else if (b.shape=="capsule") item.shape = common.createCapsuleShape(b.size.x*.5f,b.size.y-b.size.x);
            else item.shape = common.createBoxShape(rv(b.size*.5f));
            auto* collider = body->addCollider(item.shape,rp::Transform::identity());
            if (item.surface)
                collider->setUserData(const_cast<CollisionMesh3D*>(item.surface->geometry->source.get()));
            collider->setIsTrigger(b.sensor);
            collider->setCollisionCategoryBits(b.category);
            collider->setCollideWithMaskBits(b.mask);
            auto& material = collider->getMaterial();
            material.setMassDensity(b.density);
            material.setBounciness(b.restitution);
            material.setFrictionCoefficient(b.friction);
            if (!item.surface)
                body->updateMassPropertiesFromColliders();
            if (b.lockRotation) body->setAngularLockAxisFactor({0,0,0});
            updateProbe(item);
        } else if (center!=item.lastPosition || e.rotation!=item.lastRotation) {
            item.handle->setTransform(pose(center,e.rotation));
            updateProbe(item);
        }
        item.lastPosition = center; item.lastRotation = e.rotation;
        if (b.type!="static") {
            item.handle->enableGravity(b.gravity);
            item.handle->setLinearVelocity(rv(b.velocity));
            item.handle->setAngularVelocity(rv(glm::radians(b.angularVelocity)));
            item.handle->setLinearDamping(b.linearDamping);
            item.handle->setAngularDamping(b.angularDamping);
        }
    }
    attach(world);
}
void Physics::Space::simulate(World& world,std::vector<Contact>& contacts) {
    active.clear();
    const int count = world.solver3d.substeps;
    const float seconds = dt / count;
    for (int i = 0; i < count; ++i) {
        // RP3D clears external forces after each solve. A continuous load
        // lasts all tick; an impulse changes the launch velocity immediately.
        for (const auto& [name, load] : world.loads_) {
            const auto it = items.find(name);
            if (it == items.end() || it->second.instance != load.instance || it->second.definition.type != "dynamic")
                continue;
            auto* body = it->second.handle;
            const float factor = i ? 0.f : float(count);
            body->applyWorldForceAtCenterOfMass(rv(load.force + factor * load.impulse));
            body->applyWorldTorque(rv(load.torque + factor * load.angularImpulse));
        }
        backend->update(seconds);
        measure(world, seconds);
    }
    world.loads_.clear();
    contacts.insert(contacts.end(),active.begin(),active.end());
    for (auto& [name,item] : items) {
        if (item.definition.type=="static") continue;
        auto& e = world.get(name);
        const auto& t = item.handle->getTransform();
        if (!e.body3d->lockRotation) {
            const auto& q = t.getOrientation();
            e.rotation = physicsRotation({q.w, q.x, q.y, q.z});
        }
        const auto shift=e.body3d->displacement(e.rotation);
        // Subtract after resolving orientation. Respect the authored pivot
        // on even a freely rotating dynamic body.
        e.position = gv(t.getPosition())-shift;
        e.body3d->velocity = gv(item.handle->getLinearVelocity());
        e.body3d->angularVelocity =
            e.body3d->lockRotation ? Vec3(0) : glm::degrees(gv(item.handle->getAngularVelocity()));
        updateProbe(item);
        item.lastPosition = e.position+shift; item.lastRotation = e.rotation;
    }
}
std::optional<Hit> Physics::Space::raycast(Vec3 start,Vec3 direction,float length,const std::string& ignore,
                                          uint16_t mask) const {
    const auto d = glm::length(direction);
    if (!(d>1e-7f && std::isfinite(d) && length>0 && std::isfinite(length))) return {};
    const auto end=start+direction*(length/d);
    for (int i=0;i<3;++i) if (!std::isfinite(start[i]) || !std::isfinite(end[i])) return {};
    if (start==end) return {};
    Nearest callback;
    callback.ignore = ignore; callback.length = length;
    backend->raycast(rp::Ray(rv(start),rv(end)),&callback,mask);
    if (callback.result && callback.result->triangle >= 0) {
        auto& hit = *callback.result;
        const auto& item = items.at(hit.id);
        if (item.surface && item.surface->geometry->source->terrain) {
            const auto local = gv(item.handle->getLocalPoint(rv(hit.point))) / item.surface->scale;
            hit.surface = item.surface->geometry->source->sample(hit.triangle, local);
        }
    }
    return callback.result;
}
} // namespace ifscape
