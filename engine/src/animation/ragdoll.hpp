#pragma once
#include "rig.hpp"
#include <ifscape/ragdoll3d.hpp>

namespace ifscape::animation {
using Quaternion = glm::quat;
struct BodyFrame {
    Vec3 point{0};
    Quaternion rotation{1, 0, 0, 0};
};
struct BoneBody {
    std::string node, id;
    int parent = -1;
    int hingeChild = -1;
    uint64_t instance = 0;
    BodyFrame boneLocal, frozen;
    Quaternion reference{1, 0, 0, 0};
    Vec3 inverseInertia{0};
    Vec3 hingeAxis{0};
    float limit = 0, frequency = 0, mass = 0;
};
struct RagdollPlan {
    struct Body {
        BoneBody link;
        BodyFrame initial;
        Body3D collider;
        std::optional<Joint3D> joint;
    };
    std::vector<Body> bodies;
    std::optional<Body> pin;
};

BodyFrame boneFrame(Mat4 transform, const std::string& name);
Vec3 rotationVector(Quaternion q);
RagdollFrame3D blendRecovery(const Context&, const Rig&, const std::string& actor, std::span<const BoneBody> links,
                             const std::string& clip, float weight);
RagdollRecovery3D fitRecovery(const Rig&, const std::string& model, std::span<const BoneBody> links,
                              std::span<const BodyFrame> current, float scale, std::span<const std::string> clips);
RagdollPlan planRagdoll(const Context&, const std::string& actor, const Rig&, const Rig* lod, const Json& profile,
                        Vec3 velocity);
} // namespace ifscape::animation
