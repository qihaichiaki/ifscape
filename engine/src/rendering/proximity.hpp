#pragma once
#include "../animation/rig.hpp"
#include <ifscape/ifscape.hpp>

namespace ifscape::render {
struct Sightline {
    Vec4 axis{0}, size{0};
};
inline Sightline sightline(const Camera3D& camera) {
    if (camera.ortho || !camera.cutaway)
        return {};
    const auto& k = *camera.cutaway;
    const auto delta = k.center - camera.eye;
    const float span = glm::length(delta) + k.height * .5f;
    return {Vec4(delta, k.radius), Vec4(k.height * .5f, k.feather, span * span, 0)};
}

// Positive values request per-fragment range fading. A negative value is
// the fraction hidden for the entire mesh. Zero is the fully visible path.
inline float proximityFade(const Mesh& mesh, const Mat4& transform, Vec3 eye, Vec3 base = Vec3(0)) {
    if (!mesh.nearFadeHeight || !mesh.nearFade)
        return mesh.nearFade;
    const Vec3 delta = eye - Vec3(transform * Vec4(base, 1));
    const Vec3 axis(transform[1]);
    const float t = glm::clamp(glm::dot(axis, delta) / glm::max(glm::dot(axis, axis), 1.e-20f), 0.f,
                               mesh.nearFadeHeight);
    return glm::smoothstep(.5f, 1.f, glm::length(delta - axis * t) / mesh.nearFade) - 1.f;
}

// The control capsule can remain outside a prop while the body moves
// into it. Use the same pose as the visible skin, including subframes.
inline float proximityFade(const Mesh& mesh, const Mat4& transform, Vec3 eye, const animation::Rig& rig,
                           const animation::Pose& pose, const std::string& file) {
    Vec3 base(0);
    if (mesh.nearFade && !mesh.nearFadeNode.empty()) {
        base = Vec3(pose.matrices.at(rig.resolve(mesh.nearFadeNode, file))[3]);
        base.y -= .5f * mesh.nearFadeHeight;
    }
    return proximityFade(mesh, transform, eye, base);
}
} // namespace ifscape::render
