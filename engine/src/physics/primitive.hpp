#pragma once
#include "jolt.hpp"
#include <Jolt/Physics/Body/Body.h>
#include <Jolt/Physics/Body/BodyCreationSettings.h>
#include <Jolt/Physics/Body/BodyInterface.h>
#include <cmath>
#include <stdexcept>
#include <string>
#include <string_view>

namespace ifscape::jolt {
// Scene and rig primitives have diagonal inertia in body space. Preserve
// the authored mass, including small accessories on a light skeleton.
inline JPH::Body* createPrimitive(JPH::BodyInterface& api, JPH::BodyCreationSettings& settings,
                                  std::string_view name) {
    if (settings.mMotionType == JPH::EMotionType::Static)
        return api.CreateBody(settings);
    auto& mass = settings.mMassPropertiesOverride;
    mass = settings.GetMassProperties();
    const auto diagonal = mass.mInertia.GetDiagonal3();
    const auto valid = [](float v) { return v > 0 && std::isnormal(v); };
    if (!valid(mass.mMass) || !valid(diagonal.GetX()) || !valid(diagonal.GetY()) || !valid(diagonal.GetZ()))
        throw std::invalid_argument(std::string(name) + ": body3d mass or inertia outside floating-point range");
    settings.mOverrideMassProperties = JPH::EOverrideMassProperties::MassAndInertiaProvided;
    auto* body = api.CreateBody(settings);
    // MotionProperties substitutes a 1 m sphere for near-zero tensors.
    // Do not enable rotation on objects which deliberately lock it out.
    if (body && body->IsDynamic() && settings.mAllowedDOFs == JPH::EAllowedDOFs::All && diagonal.IsNearZero())
        body->GetMotionProperties()->SetInverseInertia(diagonal.Reciprocal(), JPH::Quat::sIdentity());
    return body;
}
} // namespace ifscape::jolt
