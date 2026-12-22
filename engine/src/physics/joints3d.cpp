#include "space.hpp"
#include <Jolt/Physics/Constraints/FixedConstraint.h>
#include <Jolt/Physics/Constraints/HingeConstraint.h>
#include <Jolt/Physics/Constraints/PointConstraint.h>
#include <Jolt/Physics/Constraints/SliderConstraint.h>
#include <cmath>
#include <stdexcept>
#include <type_traits>

namespace ifscape {
namespace {
using jolt::fromJolt;
using jolt::toJolt;
JPH::TwoBodyConstraint* connect(JPH::Body& a, JPH::Body& b, const Joint3D& j, JPH::Vec3Arg axis, JPH::Vec3Arg normal) {
    const auto create = [&](auto& settings) {
        settings.mPoint1 = settings.mPoint2 = toJolt(j.anchor);
        return settings.Create(a, b);
    };
    if (j.type == "hinge") {
        JPH::HingeConstraintSettings settings;
        settings.mHingeAxis1 = settings.mHingeAxis2 = axis;
        settings.mNormalAxis1 = settings.mNormalAxis2 = normal;
        return create(settings);
    }
    if (j.type == "slider") {
        JPH::SliderConstraintSettings settings;
        settings.mSliderAxis1 = settings.mSliderAxis2 = axis;
        settings.mNormalAxis1 = settings.mNormalAxis2 = normal;
        return create(settings);
    }
    if (j.type == "ball") {
        JPH::PointConstraintSettings settings;
        return create(settings);
    }
    JPH::FixedConstraintSettings settings;
    return create(settings);
}
template <class Joint> void tune(Joint& joint, const Joint3D& j, bool limits, bool motor) {
    constexpr bool hinge = std::is_same_v<Joint, JPH::HingeConstraint>;
    if (limits) {
        if constexpr (hinge)
            joint.SetLimits(j.limits ? glm::radians(j.limits->x) : -JPH::JPH_PI,
                            j.limits ? glm::radians(j.limits->y) : JPH::JPH_PI);
        else
            joint.SetLimits(j.limits ? j.limits->x : -FLT_MAX, j.limits ? j.limits->y : FLT_MAX);
    }
    if (motor) {
        if (j.motor) {
            if constexpr (hinge) {
                joint.SetTargetAngularVelocity(glm::radians(j.motor->speed));
                joint.GetMotorSettings().SetTorqueLimit(j.motor->maxForce);
            } else {
                joint.SetTargetVelocity(j.motor->speed);
                joint.GetMotorSettings().SetForceLimit(j.motor->maxForce);
            }
        }
        joint.SetMotorState(j.motor ? JPH::EMotorState::Velocity : JPH::EMotorState::Off);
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
            auto& a = *items.at(j.a).handle;
            auto& b = *items.at(j.b).handle;
            const auto axis = toJolt(j.axis).Normalized();
            const auto normal = axis.GetNormalizedPerpendicular();
            link.handle = connect(a, b, j, axis, normal);
            link.localA = a.GetInverseCenterOfMassTransform() * toJolt(j.anchor);
            link.localB = b.GetInverseCenterOfMassTransform() * toJolt(j.anchor);
            link.axisA = a.GetRotation().Conjugated() * axis;
            link.normalA = a.GetRotation().Conjugated() * normal;
            link.instance = j.state.instance;
            link.collide = j.collide;
            if (!j.collide)
                joints->excluded.insert(pairKey(a.GetID().GetIndex(), b.GetID().GetIndex()));
            system.AddConstraint(link.handle);
        }
        const bool limits = link.limits != j.limits, motor = link.motor != j.motor;
        if (!limits && !motor)
            continue;
        if (j.type == "hinge")
            tune(static_cast<JPH::HingeConstraint&>(*link.handle), j, limits, motor);
        else if (j.type == "slider")
            tune(static_cast<JPH::SliderConstraint&>(*link.handle), j, limits, motor);
        link.limits = j.limits;
        link.motor = j.motor;
    }
}

// Jolt exposes transverse impulses in two rows of its velocity Jacobian.
// Capture that basis before integration, especially on rotating platforms.
// No constraints are solved here. See SliderConstraint and
// HingeRotationConstraintPart::CalculateConstraintProperties in Jolt 5.7.
void Physics::Space::prepareReactions() {
    for (auto& [id, link] : constraints) {
        const auto rotation = link.handle->GetBody1()->GetRotation();
        link.solverAxis = rotation * link.axisA;
        if (link.handle->GetSubType() == JPH::EConstraintSubType::Slider) {
            link.tangent = rotation * link.normalA;
            link.bitangent = link.solverAxis.Cross(link.tangent);
        } else if (link.handle->GetSubType() == JPH::EConstraintSubType::Hinge) {
            const auto& hinge = static_cast<const JPH::HingeConstraint&>(*link.handle);
            auto second = hinge.GetBody2()->GetRotation() * hinge.GetLocalSpaceHingeAxis2();
            const float dot = link.solverAxis.Dot(second);
            if (dot <= 1.e-3f) {
                auto perp = second - dot * link.solverAxis;
                if (perp.LengthSq() < 1.e-6f)
                    perp = link.solverAxis.GetNormalizedPerpendicular();
                second = (.99f * perp.Normalized() + .01f * link.solverAxis).Normalized();
            }
            const auto perpendicular = second.GetNormalizedPerpendicular();
            link.tangent = perpendicular.Cross(link.solverAxis);
            link.bitangent = second.Cross(perpendicular).Cross(link.solverAxis);
        }
    }
}
void Physics::Space::measure(World& world, float seconds) {
    std::erase_if(constraints, [&](const auto& entry) {
        const auto& [id, link] = entry;
        auto& j = world.joints_.at(id);
        auto& s = j.state;
        s.active = true;
        const auto& a = *link.handle->GetBody1();
        const auto& b = *link.handle->GetBody2();
        s.worldAnchor = fromJolt(a.GetCenterOfMassTransform() * link.localA);
        s.worldAnchorB = fromJolt(b.GetCenterOfMassTransform() * link.localB);
        s.worldAxis = fromJolt(a.GetRotation() * link.axisA);
        const auto impulse = [&](const auto& transverse, float axial) {
            return link.tangent * transverse[0] + link.bitangent * transverse[1] + link.solverAxis * axial;
        };
        JPH::Vec3 linear, angular;
        if (j.type == "hinge") {
            const auto& hinge = static_cast<const JPH::HingeConstraint&>(*link.handle);
            s.angle = glm::degrees(hinge.GetCurrentAngle());
            linear = hinge.GetTotalLambdaPosition();
            angular = impulse(hinge.GetTotalLambdaRotation(),
                              hinge.GetTotalLambdaRotationLimits() + hinge.GetTotalLambdaMotor());
        } else if (j.type == "slider") {
            const auto& slider = static_cast<const JPH::SliderConstraint&>(*link.handle);
            s.translation = slider.GetCurrentPosition();
            linear = impulse(slider.GetTotalLambdaPosition(),
                             slider.GetTotalLambdaPositionLimits() + slider.GetTotalLambdaMotor());
            angular = slider.GetTotalLambdaRotation();
        } else if (j.type == "ball") {
            linear = static_cast<const JPH::PointConstraint&>(*link.handle).GetTotalLambdaPosition();
            angular = JPH::Vec3::sZero();
        } else {
            const auto& fixed = static_cast<const JPH::FixedConstraint&>(*link.handle);
            linear = fixed.GetTotalLambdaPosition();
            angular = fixed.GetTotalLambdaRotation();
        }
        s.force = fromJolt(linear) / seconds;
        s.torque = fromJolt(angular) / seconds;
        if (!finite(s.worldAnchor) || !finite(s.worldAnchorB) || !finite(s.worldAxis) || !finite(s.force) ||
            !finite(s.torque) || !std::isfinite(s.angle) || !std::isfinite(s.translation))
            throw std::runtime_error("non-finite joint reaction: " + id);
        if ((j.breakForce > 0 && glm::length(s.force) > j.breakForce) ||
            (j.breakTorque > 0 && glm::length(s.torque) > j.breakTorque)) {
            j.enabled = false;
            s.active = false;
            s.broken = true;
            detach(link);
            return true;
        }
        return false;
    });
}
} // namespace ifscape
