#pragma once
#include "rig.hpp"
#include <ifscape/inertia3d.hpp>

namespace ifscape::animation {
void advanceInertia(const Rig& rig, Mesh& mesh, const Inertia3D& tick);
void applyInertia(const Mesh& mesh, LocalPose& pose);
} // namespace ifscape::animation
