#pragma once

#include "rig.hpp"
#include <ifscape/spring3d.hpp>

namespace ifscape::animation {
struct SpringProfile {
    struct Capsule {
        size_t first{}, last{};
        Vec3 a{0}, b{0};
        float radius{}, contactHalfLife{};
    };
    struct Group {
        float omega{}, damping{}, inertia{}, velocityHalfLife{}, drag{}, gravity{}, wind{}, flutter{}, bend{};
        float limitCos{}, limitSin{};
        std::vector<size_t> colliders;
    };
    struct Link {
        size_t node{}, group{};
        std::optional<size_t> child, parent;
        Vec3 tip{0};
        float response = 1, radius{};
    };
    struct Stitch {
        size_t a{}, b{};
        float stiffness{};
    };
    struct Separation {
        size_t a{}, b{};
        float fraction{};
    };
    struct Binding {
        size_t node{}, link{};
    };
    std::string model;
    int substeps{}, iterations{};
    float teleport{};
    std::vector<Capsule> capsules;
    std::vector<Group> groups;
    std::vector<Link> links;
    std::vector<Stitch> stitches;
    std::vector<Separation> separations;
    std::vector<Binding> bindings; // nearest driver for each affected node including unkeyed tips
    SpringProfile(const Rig& rig, const std::string& model, const Json& source);
};

struct SpringPose {
    struct Joint {
        // World axes, relative to the actor's origin to retain precision.
        Vec3 pivot{0}, target{0}, targetVelocity{0}, offset{0}, velocity{0};
        glm::quat swing{1, 0, 0, 0};
    };
    std::shared_ptr<const SpringProfile> profile;
    std::vector<Joint> joints;
    struct Segment { Vec3 a, b; };
    std::vector<Segment> colliders;
    Vec3 origin{0};
    double time{};
    SpringReport3D report;
};

SpringReport3D advanceSprings(const Rig& rig, Mesh& mesh, const Mat4& actor,
                              const std::shared_ptr<const SpringProfile>& profile, const SpringTick3D& tick);
void applySprings(const Mesh& mesh, Pose& pose);
} // namespace ifscape::animation
