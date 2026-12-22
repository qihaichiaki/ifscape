#include "space.hpp"
#include "rotation3d.hpp"
#include <Jolt/Physics/Body/BodyCreationSettings.h>
#include <Jolt/Physics/Collision/CastResult.h>
#include <Jolt/Physics/Collision/RayCast.h>
#include <Jolt/Physics/Collision/Shape/BoxShape.h>
#include <Jolt/Physics/Collision/Shape/CapsuleShape.h>
#include <Jolt/Physics/Collision/Shape/SphereShape.h>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
using jolt::fromJolt;
using jolt::toJolt;
constexpr uint32_t moving = 1u << 16;
static_assert(JPH::ObjectLayerPairFilterMask::cNumBits > 16);

bool changed(const Body3D& a, const Body3D& b) {
    return a.type != b.type || a.shape != b.shape || a.size != b.size || a.sensor != b.sensor ||
           a.density != b.density || a.friction != b.friction || a.restitution != b.restitution ||
           a.lockRotation != b.lockRotation || a.category != b.category || a.mask != b.mask;
}
JPH::Quat orientation(Vec3 degrees) {
    return toJolt(glm::quat(glm::radians(degrees))).Normalized();
}
JPH::RefConst<JPH::Shape> primitive(const Body3D& b) {
    JPH::Ref<JPH::ConvexShape> shape;
    const auto half = .5f * b.size;
    const float cylinder = .5f * (b.size.y - b.size.x);
    if (!(half.x > 0) || (b.shape == "capsule" && !(cylinder > 0)) || (b.shape == "box" && !(half.y > 0 && half.z > 0)))
        throw std::invalid_argument("body3d dimensions underflow Jolt shape precision");
    if (b.shape == "sphere")
        shape = new JPH::SphereShape(half.x);
    else if (b.shape == "capsule")
        shape = new JPH::CapsuleShape(cylinder, half.x);
    else
        // Authored box edges and stair lips are sharp, including in queries.
        shape = new JPH::BoxShape(toJolt(half), 0);
    shape->SetDensity(b.density);
    return shape.GetPtr();
}

} // namespace

uint64_t Physics::Space::pairKey(uint32_t a, uint32_t b) {
    return (uint64_t(std::min(a, b)) << 32) | std::max(a, b);
}
Physics::Space::Space() {
    // Moving bodies carry one extra group bit, never accepted by a mask.
    // Keep the low 16 bits of both fields for game-defined filtering.
    layers.ConfigureLayer(JPH::BroadPhaseLayer(0), 0xffff, moving);
    system.Init(65536, 0, 32768, 16384, layers, broadFilter, pairs);
    system.SetContactListener(this);
    auto settings = system.GetPhysicsSettings();
    settings.mAllowSleeping = false; // contacts3D is a per-tick snapshot, even for stationary pairs
    settings.mPenetrationSlop = .003f;
    settings.mUseLargeIslandSplitter = false;
    system.SetPhysicsSettings(settings);
}
Physics::Space::~Space() {
    system.SetContactListener(nullptr);
    for (auto& [name, link] : constraints)
        detach(link);
    constraints.clear();
    for (auto& [name, item] : items)
        remove(item);
}
bool Physics::Space::JointFilter::CanCollide(const JPH::CollisionGroup& a, const JPH::CollisionGroup& b) const {
    return !excluded.contains(pairKey(a.GetSubGroupID(), b.GetSubGroupID()));
}
void Physics::Space::detach(const Constraint& link) {
    system.RemoveConstraint(link.handle);
    if (!link.collide) {
        const auto a = link.handle->GetBody1()->GetID(), b = link.handle->GetBody2()->GetID();
        joints->excluded.erase(pairKey(a.GetIndex(), b.GetIndex()));
    }
}
void Physics::Space::remove(Item& item) {
    if (item.handle) {
        if (item.definition.sensor)
            --sensorCount;
        auto& api = system.GetBodyInterface();
        const auto id = item.handle->GetID();
        if (item.handle->IsInBroadPhase())
            api.RemoveBody(id);
        api.DestroyBody(id);
    }
    if (item.surface)
        release(*item.surface);
}

void Physics::Space::record(const JPH::Body& a, const JPH::Body& b, const JPH::ContactManifold& manifold) {
    Contact hit;
    hit.sensor = a.IsSensor() || b.IsSensor();
    const float gap = -manifold.mPenetrationDepth;
    if (hit.sensor) {
        if (gap > 1.e-5f)
            return;
    } else {
        hit.normal = fromJolt(manifold.mWorldSpaceNormal);
        hit.points = manifold.mRelativeContactPointsOn1.size();
        for (uint32_t i = 0; i < hit.points; ++i) {
            const auto p = manifold.mRelativeContactPointsOn1[i], q = manifold.mRelativeContactPointsOn2[i];
            const float depth = (p - q).Dot(manifold.mWorldSpaceNormal);
            if (i && depth <= hit.depth)
                continue;
            hit.depth = std::max(0.f, depth);
            hit.point = fromJolt(manifold.mBaseOffset + .5f * (p + q));
        }
        const auto point = toJolt(hit.point);
        const auto va = a.GetPointVelocity(point), vb = b.GetPointVelocity(point);
        const auto v = fromJolt(va - vb);
        const auto closing = glm::dot(v, hit.normal);
        hit.closingSpeed = std::max(0.f, closing);
        hit.slidingSpeed = glm::length(v - closing * hit.normal);
        // Match Jolt's speculative velocity bias. Waiting for overlap loses
        // the actual impact speed, and can miss a bounce entirely. A separated
        // pair moving in parallel must never become a gameplay contact.
        if (gap > 1.e-5f) {
            if (closing * stepSeconds < gap)
                return;
            hit.point += .5f * (gap / closing) * fromJolt(va + vb);
        }
    }
    const auto key = pairKey(a.GetID().GetIndexAndSequenceNumber(), b.GetID().GetIndexAndSequenceNumber());
    currentPairs.insert(key);
    hit.a = *Item::get(a).id;
    hit.b = *Item::get(b).id;
    hit.spatial = true;
    hit.began = !previousPairs.contains(key);
    active.push_back(std::move(hit));
}
void Physics::Space::OnContactAdded(const JPH::Body& a, const JPH::Body& b, const JPH::ContactManifold& m,
                                    JPH::ContactSettings&) {
    record(a, b, m);
}
void Physics::Space::OnContactPersisted(const JPH::Body& a, const JPH::Body& b, const JPH::ContactManifold& m,
                                        JPH::ContactSettings&) {
    record(a, b, m);
}

void Physics::Space::create(Item& item, const World& world, const Entity& e, Vec3 center) {
    const auto& b = *e.body3d;
    item.definition = b;
    item.instance = e.instance;
    if (b.shape == "mesh")
        item.surface = acquire(world.collisionMesh(e), e.scale);
    const auto type = b.type == "dynamic"     ? JPH::EMotionType::Dynamic
                      : b.type == "kinematic" ? JPH::EMotionType::Kinematic
                                              : JPH::EMotionType::Static;
    const auto layer = JPH::ObjectLayerPairFilterMask::sGetObjectLayer(
        b.category | (type == JPH::EMotionType::Static ? 0 : moving), b.mask);
    const auto shape = item.surface ? item.surface->shape : primitive(b);
    JPH::BodyCreationSettings settings(shape, toJolt(center), orientation(e.rotation), type, layer);
    settings.mUserData = reinterpret_cast<uintptr_t>(&item);
    settings.mIsSensor = b.sensor;
    settings.mCollideKinematicVsNonDynamic = b.sensor;
    if (type == JPH::EMotionType::Dynamic && !b.sensor)
        settings.mMotionQuality = JPH::EMotionQuality::LinearCast;
    settings.mFriction = b.friction;
    settings.mRestitution = b.restitution;
    if (b.lockRotation)
        settings.mAllowedDOFs =
            JPH::EAllowedDOFs::TranslationX | JPH::EAllowedDOFs::TranslationY | JPH::EAllowedDOFs::TranslationZ;
    if (type != JPH::EMotionType::Static) {
        auto& mass = settings.mMassPropertiesOverride;
        mass = settings.GetMassProperties();
        const auto diagonal = mass.mInertia.GetDiagonal3();
        const auto valid = [](float v) { return v > 0 && std::isnormal(v); };
        if (!valid(mass.mMass) || !valid(diagonal.GetX()) || !valid(diagonal.GetY()) || !valid(diagonal.GetZ()))
            throw std::invalid_argument(e.id + ": body3d mass or inertia outside floating-point range");
        settings.mOverrideMassProperties = JPH::EOverrideMassProperties::MassAndInertiaProvided;
    }
    item.handle = system.GetBodyInterface().CreateBody(settings);
    if (!item.handle)
        throw std::runtime_error(e.id + ": exhausted Jolt body capacity");
    if (item.handle->IsDynamic() && !b.lockRotation) {
        // MotionProperties substitutes a 1 m sphere for near-zero tensors.
        // All moving scene primitives have diagonal inertia in body axes.
        // Retain Jolt's actual shape tensor even for light centimetre props.
        const auto diagonal = settings.mMassPropertiesOverride.mInertia.GetDiagonal3();
        if (diagonal.IsNearZero())
            item.handle->GetMotionProperties()->SetInverseInertia(diagonal.Reciprocal(), JPH::Quat::sIdentity());
    }
    item.handle->SetCollisionGroup({joints, 0, item.handle->GetID().GetIndex()});
    if (b.sensor)
        ++sensorCount;
}
void Physics::Space::sync(World& world) {
    system.SetGravity(toJolt(world.gravity3d));
    auto settings = system.GetPhysicsSettings();
    settings.mNumVelocitySteps = world.solver3d.velocityIterations;
    settings.mNumPositionSteps = world.solver3d.positionIterations;
    system.SetPhysicsSettings(settings);
    const auto stale = [&](const std::string& name, const Item& item) {
        auto* e = world.find(name);
        const auto* surface = item.surface;
        return !e || e->instance != item.instance || !e->body3d || changed(item.definition, *e->body3d) ||
               (surface && (surface->scale != e->scale || surface->geometry->source != world.collisionMesh(*e)));
    };
    // Jolt constraints reference their two bodies. Retire them before
    // replacing any body, including an immediate reuse of the entity ID.
    std::erase_if(constraints, [&](const auto& entry) {
        const auto& link = entry.second;
        const auto it = world.joints3D().find(entry.first);
        if (it != world.joints3D().end()) {
            const auto& joint = it->second;
            if (joint.enabled && joint.state.instance == link.instance &&
                *Item::get(*link.handle->GetBody1()).id == joint.a &&
                *Item::get(*link.handle->GetBody2()).id == joint.b && !stale(joint.a, items.at(joint.a)) &&
                !stale(joint.b, items.at(joint.b)))
                return false;
        }
        detach(link);
        return true;
    });
    for (auto it = items.begin(); it != items.end();) {
        if (stale(it->first, it->second)) {
            remove(it->second);
            it = items.erase(it);
        } else
            ++it;
    }
    const float h = dt / world.solver3d.substeps;
    // Jolt multiplies by 1 - c*h. Convert the authored implicit rate
    // 1 / (1 + d*h) without performing a second velocity integration.
    const auto damping = [h](float d) { return d / (1 + d * h); };
    auto& api = system.GetBodyInterface();
    JPH::BodyIDVector pending;
    for (const auto& [name, e] : world.entities()) {
        if (!e.body3d)
            continue;
        const auto& b = *e.body3d;
        auto [it, created] = items.try_emplace(name);
        auto& item = it->second;
        const Vec3 center = e.position + b.displacement(e.rotation);
        if (created) {
            item.id = &it->first;
            try {
                create(item, world, e, center);
            } catch (...) {
                remove(item);
                items.erase(it);
                throw;
            }
        } else if (center != item.lastPosition || e.rotation != item.lastRotation)
            api.SetPositionAndRotation(item.handle->GetID(), toJolt(center), orientation(e.rotation),
                                       JPH::EActivation::DontActivate);
        auto& body = *item.handle;
        // Bodies created before a failed mesh import are still valid.
        // Submit all pending bodies atomically on the next successful sync.
        if (!body.IsInBroadPhase())
            pending.push_back(body.GetID());
        item.lastPosition = center;
        item.lastRotation = e.rotation;
        if (!body.IsStatic()) {
            auto& motion = *body.GetMotionProperties();
            motion.SetGravityFactor(b.gravity ? 1.f : 0.f);
            motion.SetLinearDamping(damping(b.linearDamping));
            motion.SetAngularDamping(damping(b.angularDamping));
            body.SetLinearVelocityClamped(toJolt(b.velocity));
            body.SetAngularVelocityClamped(toJolt(glm::radians(b.angularVelocity)));
        }
    }
    if (!pending.empty()) {
        const int n = int(pending.size());
        auto state = api.AddBodiesPrepare(pending.data(), n);
        api.AddBodiesFinalize(pending.data(), n, state, JPH::EActivation::Activate);
    }
    attach(world);
}
void Physics::Space::simulate(World& world, std::vector<Contact>& contacts) {
    active.clear();
    const int count = world.solver3d.substeps;
    stepSeconds = dt / count;
    for (int i = 0; i < count; ++i) {
        for (const auto& [name, load] : world.loads_) {
            const auto it = items.find(name);
            if (it == items.end() || it->second.instance != load.instance || !it->second.handle->IsDynamic())
                continue;
            auto& body = *it->second.handle;
            if (!i) {
                body.AddImpulse(toJolt(load.impulse));
                body.AddAngularImpulse(toJolt(load.angularImpulse));
            }
            body.AddForce(toJolt(load.force));
            body.AddTorque(toJolt(load.torque));
        }
        currentPairs.clear();
        prepareReactions();
        const auto error = system.Update(stepSeconds, 1, &scratch, &jobs);
        if (error != JPH::EPhysicsUpdateError::None)
            throw std::runtime_error("Jolt scene update exceeded contact capacity, error " +
                                     std::to_string(static_cast<unsigned>(error)));
        previousPairs.swap(currentPairs);
        measure(world, stepSeconds);
    }
    world.loads_.clear();
    contacts.insert(contacts.end(), std::make_move_iterator(active.begin()), std::make_move_iterator(active.end()));
    for (auto& [name, item] : items) {
        const auto& body = *item.handle;
        if (body.IsStatic())
            continue;
        auto& e = world.get(name);
        if (!e.body3d->lockRotation)
            e.rotation = physicsRotation(fromJolt(body.GetRotation()));
        const auto shift = e.body3d->displacement(e.rotation);
        e.position = fromJolt(body.GetPosition()) - shift;
        e.body3d->velocity = fromJolt(body.GetLinearVelocity());
        e.body3d->angularVelocity =
            e.body3d->lockRotation ? Vec3(0) : glm::degrees(fromJolt(body.GetAngularVelocity()));
        item.lastPosition = e.position + shift;
        item.lastRotation = e.rotation;
    }
}

std::optional<Hit> Physics::Space::raycast(Vec3 start, Vec3 direction, float length, const std::string& ignore,
                                           uint16_t mask) const {
    const auto d = glm::length(direction);
    if (!(mask && d > 1.e-7f && std::isfinite(d) && length > 0 && std::isfinite(length)))
        return {};
    const auto delta = direction * (length / d);
    for (int i = 0; i < 3; ++i)
        if (!std::isfinite(start[i]) || !std::isfinite(start[i] + delta[i]))
            return {};
    if (start == start + delta)
        return {};
    struct Nearest final : JPH::CastRayCollector {
        const JPH::RRayCast& ray;
        const JPH::Body* current{};
        std::optional<Hit> result;
        explicit Nearest(const JPH::RRayCast& r) : ray(r) {}
        void OnBody(const JPH::Body& body) override { current = &body; }
        void AddHit(const JPH::RayCastResult& hit) override {
            const auto& body = *current;
            const auto& item = Item::get(body);
            const int face = item.surface ? item.surface->triangle(hit.mSubShapeID2) : -1;
            if (result &&
                std::tie(result->distance, result->id, result->triangle) <= std::tie(hit.mFraction, *item.id, face))
                return;
            const auto point = ray.GetPointOnRay(hit.mFraction);
            auto n = body.GetWorldSpaceSurfaceNormal(hit.mSubShapeID2, point);
            if (n.Dot(ray.mDirection) > 0)
                n = -n;
            result = Hit{*item.id, fromJolt(point), fromJolt(n), hit.mFraction, face};
            if (item.surface) {
                result->material = item.surface->geometry->source->material(face);
                result->surface = item.surface->sample(face, fromJolt(body.GetInverseCenterOfMassTransform() * point));
            }
            // Strict inequality in shape tests must still admit equal-distance ties.
            UpdateEarlyOutFraction(std::nextafter(hit.mFraction, 2.f));
        }
    };
    const JPH::RRayCast ray(toJolt(start), toJolt(delta));
    Nearest nearest(ray);
    const QueryFilter filter({ignore, mask});
    JPH::RayCastSettings settings;
    settings.mBackFaceModeTriangles = JPH::EBackFaceMode::CollideWithBackFaces;
    settings.mTreatConvexAsSolid = false;
    system.GetNarrowPhaseQuery().CastRay(ray, settings, nearest, {}, filter, filter);
    if (nearest.result)
        nearest.result->distance *= length;
    return nearest.result;
}
} // namespace ifscape
