#pragma once
#include "physics/articulation.hpp"
#include <cmath>

namespace ifscape::animation {
// Columns apply r x impulse in the actor's world-aligned simulation space.
inline glm::mat3 torqueMatrix(Vec3 r) {
    return {{0, r.z, -r.y}, {-r.z, 0, r.x}, {r.y, -r.x, 0}};
}

// Differentiate Exp(a Log(R)) with a world-space perturbation on the
// left. Along the rotation axis the rate is a. In the perpendicular
// plane a J_l(a phi) J_l(phi)^-1 is a scaled half-angle rotation.
inline glm::mat3 grantRate(glm::quat q, float a) {
    if (q.w < 0)
        q = -q;
    const Vec3 vector(q.x, q.y, q.z);
    const auto sine = glm::length(vector);
    if (sine < 1.e-6f)
        return glm::mat3(a) + (a * (a - 1)) * torqueMatrix(vector);
    const auto half = std::atan2(sine, q.w);
    const auto axis = vector / sine;
    const auto width = std::sin(a * half) / sine;
    const auto turn = glm::mat3_cast(glm::angleAxis((a - 1) * half, axis));
    return width * turn + (a - width) * glm::outerProduct(axis, axis);
}

// An animated receiver and its keyed descendants inherit displacement
// at the source bone pivot, but rotate about the receiver's own pivot.
// The linear and angular paths therefore have different moment arms.
struct GrantTransform {
    Vec3 pivot, shift, lever;
    glm::quat turn;
    glm::mat3 rate;
    float factor;

    GrantTransform(const articulation::Frame& solved, const articulation::Frame& target, Vec3 arm, Vec3 center,
                   float translation, float rotation)
        : pivot(center), lever(solved.rotation * arm), factor(translation) {
        shift = (solved.center + lever - (target.center + target.rotation * arm)) * translation;
        const auto delta = glm::normalize(solved.rotation * glm::conjugate(target.rotation));
        turn = glm::slerp(glm::quat(1, 0, 0, 0), delta, rotation);
        rate = grantRate(delta, rotation);
    }
    Vec3 point(Vec3 original) const { return pivot + shift + turn * (original - pivot); }
    glm::mat3 torque(Vec3 applied) const {
        return factor * torqueMatrix(lever) + glm::transpose(rate) * torqueMatrix(applied - pivot - shift);
    }
};
} // namespace ifscape::animation
