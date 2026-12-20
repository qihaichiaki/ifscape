#include "space.hpp"
#include <cmath>
#include <stdexcept>
#include <type_traits>

namespace ifscape {
namespace {
rp::Vector3 rpVector(Vec3 p) {
    return {p.x, p.y, p.z};
}
Vec3 vector(const rp::Vector3& p) {
    return {p.x, p.y, p.z};
}
rp::Joint* connect(rp::PhysicsWorld& world, rp::RigidBody* a, rp::RigidBody* b, const Joint3D& j) {
    const auto create = [&](auto info) {
        info.isCollisionEnabled = j.collide;
        return world.createJoint(info);
    };
    const auto anchor = rpVector(j.anchor), axis = rpVector(glm::normalize(j.axis));
    if (j.type == "hinge")
        return create(rp::HingeJointInfo(a, b, anchor, axis));
    if (j.type == "slider")
        return create(rp::SliderJointInfo(a, b, anchor, axis));
    if (j.type == "ball")
        return create(rp::BallAndSocketJointInfo(a, b, anchor));
    return create(rp::FixedJointInfo(a, b, anchor));
}

template <class Joint> void tune(Joint& joint, const Joint3D& j, bool changeLimits, bool changeMotor) {
    constexpr bool hinge = std::is_same_v<Joint, rp::HingeJoint>;
    if (changeLimits) {
        if (j.limits) {
            if constexpr (hinge) {
                joint.setMinAngleLimit(glm::radians(j.limits->x));
                joint.setMaxAngleLimit(glm::radians(j.limits->y));
            } else {
                joint.setMinTranslationLimit(j.limits->x);
                joint.setMaxTranslationLimit(j.limits->y);
            }
        }
        joint.enableLimit(j.limits.has_value());
    }
    if (changeMotor) {
        if (j.motor) {
            if constexpr (hinge) {
                joint.setMotorSpeed(glm::radians(j.motor->speed));
                joint.setMaxMotorTorque(j.motor->maxForce);
            } else {
                joint.setMotorSpeed(j.motor->speed);
                joint.setMaxMotorForce(j.motor->maxForce);
            }
        }
        if (joint.isMotorEnabled() != j.motor.has_value())
            joint.enableMotor(j.motor.has_value());
    }
}
bool finite(Vec3 p) {
    return std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z);
}
} // namespace
void Physics::Space::attach(const World& world) {
    for (const auto& [id, j] : world.joints3D()) {
        if (!j.enabled)
            continue;
        auto [it, created] = constraints.try_emplace(id);
        auto& link = it->second;
        if (created) {
            const auto a = items.at(j.a).handle;
            const auto b = items.at(j.b).handle;
            link.handle = connect(*backend, a, b, j);
            link.localA = a->getLocalPoint(rpVector(j.anchor));
            link.localB = b->getLocalPoint(rpVector(j.anchor));
            link.axisA = a->getLocalVector(rpVector(glm::normalize(j.axis)));
            link.instance = j.state.instance;
        }
        const bool limits = link.limits != j.limits, motor = link.motor != j.motor;
        if (!limits && !motor)
            continue;
        if (j.type == "hinge")
            tune(*static_cast<rp::HingeJoint*>(link.handle), j, limits, motor);
        else if (j.type == "slider")
            tune(*static_cast<rp::SliderJoint*>(link.handle), j, limits, motor);
        link.limits = j.limits;
        link.motor = j.motor;
    }
}
void Physics::Space::measure(World& world, float seconds) {
    std::erase_if(constraints, [&](const auto& entry) {
        const auto& [id, link] = entry;
        auto& j = world.joints_.at(id);
        auto& s = j.state;
        s.active = true;
        const auto a = link.handle->getBody1();
        const auto b = link.handle->getBody2();
        s.worldAnchor = vector(a->getWorldPoint(link.localA));
        s.worldAnchorB = vector(b->getWorldPoint(link.localB));
        s.worldAxis = vector(a->getWorldVector(link.axisA));
        s.force = vector(link.handle->getReactionForce(seconds));
        s.torque = vector(link.handle->getReactionTorque(seconds));
        if (j.type == "hinge") {
            s.angle = glm::degrees(static_cast<rp::HingeJoint*>(link.handle)->getAngle());
            if (!j.limits)
                s.angle = std::remainder(s.angle, 360.f);
        }
        if (j.type == "slider")
            s.translation = static_cast<rp::SliderJoint*>(link.handle)->getTranslation();
        if (!finite(s.worldAnchor) || !finite(s.worldAnchorB) || !finite(s.worldAxis) || !finite(s.force) ||
            !finite(s.torque) || !std::isfinite(s.angle) || !std::isfinite(s.translation))
            throw std::runtime_error("non-finite joint reaction: " + id);
        if ((j.breakForce > 0 && glm::length(s.force) > j.breakForce) ||
            (j.breakTorque > 0 && glm::length(s.torque) > j.breakTorque)) {
            // Keep the triggering sample readable through afterPhysics.
            // No further substep should see this constraint.
            j.enabled = false;
            s.active = false;
            s.broken = true;
            backend->destroyJoint(link.handle);
            return true;
        }
        return false;
    });
}
} // namespace ifscape
