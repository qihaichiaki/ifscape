#pragma once
#include "spring_contact.hpp"
#include <functional>

namespace ifscape::animation::springs {
std::shared_ptr<const SoftFabric> compileFabric(SpringProfile& profile, const Rig& rig, const Json& source,
        const std::map<std::string, size_t>& indices, const std::vector<std::optional<size_t>>& drivers);
using Scenery = std::function<Vec3(Vec3, float)>;
void advanceFabric(const Pose& pose, SpringPose& state, const SpringPose* prior, const SpringTick3D& tick,
                   const glm::mat3& axes, float scale, std::vector<Particle>& particles, const Scenery& scenery);
} // namespace ifscape::animation::springs
