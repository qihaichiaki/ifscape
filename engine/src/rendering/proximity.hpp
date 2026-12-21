#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape::render {
// Positive values request per-fragment range fading. A negative value is
// the fraction hidden for the entire mesh. Zero is the fully visible path.
inline float proximityFade(const Mesh& mesh, const Mat4& transform, Vec3 eye) {
    if (!mesh.nearFadeHeight || !mesh.nearFade)
        return mesh.nearFade;
    const Vec3 delta = eye - Vec3(transform[3]);
    const Vec3 axis(transform[1]);
    const float t = glm::clamp(glm::dot(axis, delta) / glm::max(glm::dot(axis, axis), 1.e-20f), 0.f,
                               mesh.nearFadeHeight);
    return glm::smoothstep(.5f, 1.f, glm::length(delta - axis * t) / mesh.nearFade) - 1.f;
}
} // namespace ifscape::render
