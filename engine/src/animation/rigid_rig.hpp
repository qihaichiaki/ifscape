#pragma once
#include "spring.hpp"
#include "physics/articulation.hpp"

namespace ifscape::animation {
struct RigidRig {
    struct Binding {
        int node;
        unsigned mode;
        articulation::Frame offset;
    };
    struct Grant {
        size_t node, source;
        float shift, turn;
    };
    struct Drive {
        size_t node{};
        int parent{-1};
        Vec3 axis{0};
        bool hinge{};
        float inverseInertia{}, omega{}, damping{};
        Vec3 project(Vec3 torque) const {
            const auto axial = axis * glm::dot(torque, axis);
            return hinge ? axial : torque - axial;
        }
    };
    std::vector<Drive> drives;
    std::vector<int> driveOf, driveForCapsule;
    void readDrives(const Rig& rig, const SpringProfile& profile, const Json& data);
    float unit{};
    std::vector<Binding> bindings;
    std::vector<int> driver;
    std::vector<Grant> grants;
    std::vector<size_t> order;
    // Optional render-space correction. Only mode 1 allows translation.
    std::vector<std::optional<size_t>> carrier;
    std::vector<std::pair<size_t, size_t>> edges;
    float maxShift{}, release{}, response{}, smoothing{}, pressureHz{};
    unsigned passes{4};
    std::unique_ptr<articulation::Solver> solver;
    size_t count{};
    RigidRig(const Rig& rig, const std::string& path, const Json& data);
};
struct RigidPose {
    struct Tracking {
        articulation::Frame target;
        Vec3 angle{0}, velocity{0};
    };
    std::vector<Tracking> tracking;
    articulation::History history;
    std::vector<Mat4> correction;
    std::vector<Vec3> shifts, surfaceOffsets, inside;
    float scale{};
};
std::unique_ptr<articulation::Surface> rigidPressure(const Pose& source, SpringPose& next, RigidPose& pose,
                                                     const SpringPose* prior, glm::quat rotation);
void fitRigidSkin(const Pose& source, SpringPose& next, RigidPose& pose, const RigidPose* previous, float seconds);
void rotateDrives(const RigidRig& rig, const RigidPose& state, Pose& pose, const Hierarchy& tree);
void advanceRigidRig(const Rig& rig, Pose& source, SpringPose& next, const SpringPose* prior, glm::quat rotation,
                     float scale, const SpringTick3D& tick);
} // namespace ifscape::animation
