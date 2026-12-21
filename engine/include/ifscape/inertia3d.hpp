#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {
// Capture the composed animation once per tick, before IK and secondary motion.
// Half-life zero tracks the unfiltered pose and its angular velocity exactly.
struct Inertia3D {
    std::string root;
    std::vector<std::string> exclude;
    bool modelSpaceRotation = false, reset = false;
    float seconds = 1.f / 60, halfLife = 0, weight = 1;
    void step(Context& c, const std::string& id) const;
};
} // namespace ifscape
