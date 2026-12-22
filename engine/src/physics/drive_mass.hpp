#pragma once
#include "articulation.hpp"

namespace ifscape::articulation {
// Rotational DOFs in parent-before-child order. Lengths, mass and inertia
// use the same author units as the simulated bodies.
struct Motor {
    int parent{-1};
    Vec3 axis{0}, center{0};
    bool hinge{};
    float inertia{}, mass{}, omega{}, damping{};
};

struct MotorSample {
    const Motor* motor{};
    Frame pivot;
    Vec3 angle{0}, velocity{0}, impulse{0};
    Vec3 prediction{0};
};

// Joint-space inverse effective mass in 3x3 blocks. The prediction and
// contact responses must use the same implicit actuator for this step.
void solveDriveMass(std::span<MotorSample> samples, float h, std::span<glm::mat3> inverse);
} // namespace ifscape::articulation
