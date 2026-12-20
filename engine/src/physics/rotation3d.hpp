#pragma once
#include <glm/gtc/quaternion.hpp>
#include <cmath>

namespace ifscape {
// Preserve a simulated orientation across the Euler-valued Entity API.
// Near +/-90 degrees the ordinary float extraction loses both outer angles.
inline glm::vec3 physicsRotation(glm::quat q) {
    if (std::abs(2 * (q.w * q.y - q.x * q.z)) < .999f)
        return glm::degrees(glm::eulerAngles(q));
    const auto m = glm::mat3_cast(glm::normalize(glm::dquat(q)));
    const double c = std::hypot(m[0].x, m[0].y);
    const double x = c < 1.e-7 ? std::atan2(-m[2].y, m[1].y) : std::atan2(m[1].z, m[2].z);
    const double z = c < 1.e-7 ? 0 : std::atan2(m[0].y, m[0].x);
    return glm::vec3(glm::degrees(glm::dvec3(x, std::atan2(-m[0].z, c), z)));
}
} // namespace ifscape
