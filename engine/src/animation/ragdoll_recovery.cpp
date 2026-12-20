#include "ragdoll.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::animation {
RagdollRecovery3D fitRecovery(const Rig& rig, const std::string& model, std::span<const BoneBody> links,
                              std::span<const BodyFrame> current, float scale, std::span<const std::string> clips) {
    std::array<size_t, 16> nodes;
    double mass = 0;
    float reach = 0;
    for (size_t i = 0; i < links.size(); ++i) {
        nodes[i] = rig.resolve(links[i].node, model);
        mass += links[i].mass;
        reach = std::max(reach, glm::distance(current[i].point, current.front().point) +
                                    glm::length(links[i].boneLocal.point));
    }
    // Mark each joint's three local axes as well as its position. This
    // distinguishes e.g. a prone pose from a similarly extended supine pose.
    const float lever = .3f * reach;
    Pose pose;
    PoseWorkspace work;
    Mesh mesh;
    mesh.model = model;
    mesh.loop = false;
    RagdollRecovery3D best;
    for (const auto& name : clips) {
        const auto clip = rig.clips().find(name);
        if (clip == rig.clips().end())
            throw std::invalid_argument(model + ": missing recovery animation " + name);
        mesh.animation = name;
        rig.evaluate(mesh, false, pose, work, PoseOutput::Sockets);
        Vec3 pivot(0);
        double cosine = 0, sine = 0, sum = 0;
        for (size_t i = 0; i < links.size(); ++i) {
            rig.resolveJoint(pose, work, nodes[i]);
            auto start = boneFrame(pose.matrices[nodes[i]], links[i].node);
            start.point *= scale;
            if (!i)
                pivot = start.point;
            const auto add = [&](glm::dvec3 a, glm::dvec3 b) {
                const double weight = links[i].mass;
                cosine += weight * (a.x * b.x + a.z * b.z);
                sine += weight * (a.z * b.x - a.x * b.z);
                sum += weight * (glm::dot(a, a) + glm::dot(b, b) - 2 * a.y * b.y);
            };
            add(start.point - pivot, current[i].point - current.front().point);
            const auto a = glm::mat3_cast(start.rotation), b = glm::mat3_cast(current[i].rotation);
            for (int k = 0; k < 3; ++k)
                add(lever * a[k], lever * b[k]);
        }
        // Least squares around the root pivot with gravity held vertical.
        const float error = float(std::sqrt(std::max(0., sum - 2 * std::hypot(sine, cosine)) / mass));
        if (best.clip.empty() || error < best.error) {
            const float yaw = float(std::atan2(sine, cosine));
            const auto root = current.front().point - glm::angleAxis(yaw, Vec3(0, 1, 0)) * pivot;
            best = {name, root, glm::degrees(yaw), clip->second.duration, error};
        }
    }
    return best;
}
} // namespace ifscape::animation
