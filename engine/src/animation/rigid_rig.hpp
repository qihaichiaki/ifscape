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
    float unit{};
    std::vector<Binding> bindings;
    std::vector<int> driver;
    std::vector<Grant> grants;
    std::vector<size_t> order;
    std::unique_ptr<articulation::Solver> solver;
    size_t count{};
    RigidRig(const Rig& rig, const std::string& path, const Json& data);
};
struct RigidPose {
    articulation::History history;
    std::vector<Mat4> correction;
    float scale{};
};
void advanceRigidRig(const Rig& rig, const Pose& source, SpringPose& next, const SpringPose* prior, glm::quat rotation,
                     float scale, const SpringTick3D& tick);
} // namespace ifscape::animation
