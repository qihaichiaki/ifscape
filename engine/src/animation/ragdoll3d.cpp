#include "ragdoll.hpp"
#include "physics/rotation3d.hpp"
#include "runtime/runtime.hpp"
#include <algorithm>
#include <cmath>
#include <numbers>
#include <stdexcept>

namespace ifscape {
Vec3 animation::rotationVector(Quaternion q) {
    if (q.w < 0)
        q = -q;
    const Vec3 axis(q.x, q.y, q.z);
    const float length = glm::length(axis);
    return length < 1.e-7f ? Vec3(0) : axis * (2 * std::atan2(length, q.w) / length);
}
namespace {
using animation::BodyFrame;
using animation::BoneBody;
using animation::boneFrame;
using animation::rotationVector;
using Q = glm::quat;
const Q identity(1, 0, 0, 0);
BodyFrame physical(const Entity& e) {
    return {e.position, Q(glm::radians(e.rotation))};
}
const Entity& body(const World& w, const BoneBody& bone) {
    const auto& e = w.get(bone.id);
    if (e.instance != bone.instance || !e.body3d)
        throw std::invalid_argument(bone.id + ": ragdoll body was removed or replaced, reset first");
    return e;
}
glm::mat3 inverseInertia(const BoneBody& b, Q q) {
    const auto basis = glm::mat3_cast(q);
    return glm::mat3(basis[0] * b.inverseInertia.x, basis[1] * b.inverseInertia.y, basis[2] * b.inverseInertia.z) *
           glm::transpose(basis);
}

// Apply equal and opposite torque throughout the tick. The rigid-body solver still
// owns all contacts, anchor constraints and hard hinge limits.
void regulate(World& w, const BoneBody& child, const BoneBody& parent, Q desired) {
    const auto& a = body(w, parent);
    const auto& b = body(w, child);
    const Q qa = physical(a).rotation, qb = physical(b).rotation;
    const Vec3 relative = glm::radians(b.body3d->angularVelocity - a.body3d->angularVelocity);
    Vec3 delta(0);
    if (child.frequency > 0) {
        const Vec3 error = rotationVector(qa * desired * glm::conjugate(qb));
        const float omega = 2 * std::numbers::pi_v<float> * child.frequency;
        // Implicit damping bounds high-frequency drives on the fixed clock.
        const float u = omega * dt;
        delta = (error * (omega * u) - relative * (2 * u + u * u)) / ((1 + u) * (1 + u));
        const auto& joint = w.joints3D().at(child.id);
        if (joint.type == "hinge") {
            const auto axis = joint.state.active ? joint.state.worldAxis : joint.axis;
            delta = axis * glm::dot(delta, axis);
        }
    }
    if (child.limit > 0) {
        const Vec3 d = rotationVector(qb * glm::conjugate(qa * child.reference));
        const float angle = glm::length(d);
        if (angle > child.limit) {
            const auto axis = d / angle;
            delta -= axis * std::max(0.f, glm::dot(relative + delta, axis) + 24 * (angle - child.limit));
        }
    }
    const float length = glm::length(delta);
    if (length < 1.e-5f)
        return;
    const auto inertia = inverseInertia(child, qb) + inverseInertia(parent, qa);
    const Vec3 torque = glm::inverse(inertia) * (delta * (std::min(1.f, 12.f / length) / dt));
    w.torque3D(b.id, torque);
    if (a.body3d->type == "dynamic")
        w.torque3D(a.id, -torque);
}
} // namespace

struct Ragdoll3D::State {
    std::string actor, model;
    uint64_t owner{};
    std::vector<BoneBody> links;
    std::optional<BoneBody> pin;
    std::map<std::string, std::string> names;
    bool released = false;

    void check(const World& w) const {
        const auto& e = w.get(actor);
        if (e.instance != owner || !e.mesh || e.mesh->model != model)
            throw std::invalid_argument(actor + ": ragdoll actor or model changed, reset first");
    }
    void erase(World& w) const {
        const auto remove = [&](const BoneBody& link) {
            const auto* e = w.find(link.id);
            if (e && e->instance == link.instance && e->ownerInstance == owner)
                w.destroy(link.id);
        };
        for (const auto& link : links)
            remove(link);
        if (pin)
            remove(*pin);
    }
};

Ragdoll3D::Ragdoll3D() = default;
Ragdoll3D::~Ragdoll3D() = default;

void Ragdoll3D::start(Context& c, const std::string& actor, const Json& profile, Vec3 velocity) {
    if (state_)
        throw std::logic_error("reset the previous ragdoll before starting another");
    if (!c.session_)
        throw std::logic_error("ragdoll3D requires an active session");
    auto& w = c.world;
    const auto& e = w.get(actor);
    if (!e.mesh || e.mesh->model.starts_with("@") || !e.mesh->instances.empty())
        throw std::invalid_argument(actor + ": ragdoll3D requires a single glTF mesh");
    auto data = std::make_unique<State>();
    data->owner = e.instance;
    data->actor = actor;
    data->model = e.mesh->model;
    try {
        auto& sockets = c.session_->sockets;
        auto& assets = *c.session_->assets;
        const auto& rig = sockets.rig(assets, data->model);
        const animation::Rig* lod = nullptr;
        if (!e.mesh->lodModel.empty() && !e.mesh->lodModel.starts_with("@")) {
            const auto& other = sockets.rig(assets, e.mesh->lodModel);
            if (!other.clips().empty())
                lod = &other;
        }
        auto plan = animation::planRagdoll(c, actor, rig, lod, profile, velocity);
        data->links.reserve(plan.bodies.size());
        const auto spawn = [&](BoneBody& link, const animation::RagdollPlan::Body& part) {
            auto& item = w.create(link.id);
            item.visible = false;
            item.ownerInstance = e.instance;
            link.instance = item.instance;
            item.position = part.initial.point;
            item.rotation = physicsRotation(part.initial.rotation);
            item.body3d = part.collider;
            if (part.joint)
                w.setJoint3D(link.id, *part.joint);
        };
        if (plan.pin)
            spawn(data->pin.emplace(plan.pin->link), *plan.pin);
        for (const auto& part : plan.bodies) {
            auto& link = data->links.emplace_back(part.link);
            data->names.emplace(link.node, link.id);
            spawn(link, part);
        }
    } catch (const std::exception& error) {
        data->erase(w);
        throw std::invalid_argument(actor + " ragdoll3D (" + data->model + "): " + error.what());
    }
    state_ = std::move(data);
}
bool Ragdoll3D::owns(const World& world) const {
    if (!state_)
        return false;
    const auto it = world.entities().find(state_->actor);
    return it != world.entities().end() && it->second.instance == state_->owner;
}
bool Ragdoll3D::active() const {
    return state_ && !state_->released;
}
const std::map<std::string, std::string>& Ragdoll3D::bodies() const {
    if (!active())
        throw std::logic_error("no active ragdoll bodies");
    return state_->names;
}

void Ragdoll3D::drive(Context& c) const {
    if (!active())
        throw std::logic_error("no active ragdoll to drive");
    auto& w = c.world;
    const auto& s = *state_;
    s.check(w);
    if (c.frozen)
        return;
    if (s.pin) {
        const auto& pin = body(w, *s.pin);
        const auto& root = s.links.front();
        const auto goal = boneFrame(c.socket(s.actor, root.node), root.node);
        auto& motion = *w.get(pin.id).body3d;
        motion.velocity = (goal.point - pin.position) / dt;
        // Invert the integrator's normalized quaternion step for a
        // kinematic target. A half-turn in one solve is singular.
        const auto turn = rotationVector(goal.rotation * glm::conjugate(physical(pin).rotation));
        const auto half = glm::length(turn) / (2 * std::max(1, int(w.solver3d.substeps)));
        const float correction = half < 1.e-4f ? 1.f : std::tan(std::min(half, 1.45f)) / half;
        motion.angularVelocity = glm::degrees(turn * (correction / dt));
    }
    for (const auto& link : s.links) {
        if (link.parent < 0 && !s.pin)
            continue;
        const auto& parent = link.parent < 0 ? *s.pin : s.links[link.parent];
        Q desired = link.reference;
        if (link.frequency > 0 && link.parent >= 0) {
            const auto aim = [&](const BoneBody& b) {
                return boneFrame(c.socket(s.actor, b.node), b.node).rotation * glm::inverse(b.boneLocal.rotation);
            };
            desired = glm::inverse(aim(parent)) * aim(link);
        }
        regulate(w, link, parent, desired);
    }
}

RagdollFrame3D Ragdoll3D::pose(const Context& c, float weight, const std::string& recovery) const {
    if (!state_)
        throw std::logic_error("no ragdoll to sample");
    if (!(weight >= 0 && weight <= 1))
        throw std::invalid_argument("ragdoll weight must be in [0,1]");
    const auto& s = *state_;
    s.check(c.world);
    if (weight > 0 && c.world.get(s.actor).mesh->constraints.size() + s.links.size() > 16)
        throw std::invalid_argument(s.actor + ": ragdoll and existing pose constraints exceed 16 controls");
    if (!recovery.empty()) {
        if (!s.released || s.pin || !c.session_)
            throw std::logic_error("ragdoll recovery needs a released free skeleton");
        const auto& rig = c.session_->sockets.rig(*c.session_->assets, s.model);
        if (!rig.clips().contains(recovery))
            throw std::invalid_argument(s.model + ": missing recovery animation " + recovery);
        if (weight > 0 && weight < 1)
            return animation::blendRecovery(c, rig, s.actor, s.links, recovery, weight);
    }
    const auto inverse = glm::conjugate(boneFrame(c.world.matrix(s.actor), s.actor).rotation);
    RagdollFrame3D frame;
    std::array<Q, 16> base, target, blended;
    if (weight > 0)
        frame.constraints.reserve(s.links.size());
    for (size_t i = 0; i < s.links.size(); ++i) {
        const auto& link = s.links[i];
        const auto source = i && !weight ? BodyFrame{} : boneFrame(c.socket(s.actor, link.node), link.node);
        const auto* e = s.released ? nullptr : &body(c.world, link);
        const auto transform = e ? physical(*e) : link.frozen;
        if (e) {
            frame.speed = std::max(frame.speed, glm::length(e->body3d->velocity));
            if (link.parent >= 0 || s.pin) {
                const auto& joint = c.world.joints3D().at(link.id).state;
                frame.separation = std::max(frame.separation, glm::distance(joint.worldAnchor, joint.worldAnchorB));
            }
        }
        if (!i) {
            frame.pivot = transform.point + transform.rotation * link.boneLocal.point;
            if (!s.pin)
                frame.offset = (frame.pivot - source.point) * weight;
            if (e)
                frame.velocity = e->body3d->velocity;
        }
        if (!weight)
            continue;
        base[i] = source.rotation;
        target[i] = transform.rotation * link.boneLocal.rotation;
        const auto parent = link.parent;
        // Interpolate relative to the nearest driven ancestor, so a partial
        // blend never applies an ancestor's influence twice down a chain.
        const Q from = parent < 0 ? base[i] : blended[parent] * glm::conjugate(base[parent]) * base[i];
        const Q to = parent < 0 ? target[i] : blended[parent] * glm::conjugate(target[parent]) * target[i];
        const auto delta = glm::normalize(to * glm::conjugate(from));
        blended[i] = glm::normalize(glm::slerp(identity, delta, weight) * from);
        auto& rotate = frame.constraints.emplace_back();
        rotate.node = link.node;
        rotate.type = "rotate";
        rotate.target = glm::degrees(inverse * rotationVector(delta));
        rotate.weight = weight;
    }
    return frame;
}

RagdollRecovery3D Ragdoll3D::align(const Context& c, std::span<const std::string> clips) const {
    if (!state_ || state_->pin || !c.session_)
        throw std::logic_error("ragdoll recovery needs a free skeleton in an active session");
    const auto& s = *state_;
    s.check(c.world);
    if (clips.empty() || clips.size() > 16)
        throw std::invalid_argument(s.actor + ": expected 1..16 recovery clips");
    const auto& rig = c.session_->sockets.rig(*c.session_->assets, s.model);
    std::array<BodyFrame, 16> current;
    for (size_t i = 0; i < s.links.size(); ++i) {
        const auto& link = s.links[i];
        const auto f = s.released ? link.frozen : physical(body(c.world, link));
        current[i] = {f.point + f.rotation * link.boneLocal.point, f.rotation * link.boneLocal.rotation};
    }
    const auto scale = glm::length(Vec3(c.world.matrix(s.actor)[0]));
    return animation::fitRecovery(rig, s.model, s.links, std::span(current).first(s.links.size()), scale, clips);
}

void Ragdoll3D::release(World& w) {
    if (!active())
        return;
    state_->check(w);
    for (auto& link : state_->links)
        link.frozen = physical(body(w, link));
    state_->erase(w);
    state_->released = true;
}
void Ragdoll3D::reset(World& w) {
    if (active())
        state_->erase(w);
    state_.reset();
}
} // namespace ifscape
