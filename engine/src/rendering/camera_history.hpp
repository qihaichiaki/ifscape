#pragma once
#include "ifscape/ifscape.hpp"
#include <algorithm>

namespace ifscape::render::cameraHistory {
// Stratified along both axes. Keep adjacent taps dispersed even at a
// half-pixel pan, where an alternating +/- quarter pixel would phase lock.
inline constexpr Vec2 sequence[] = {{5, 9},    {13, 15}, {-5, -1}, {-1, -7},  {-9, 5},  {-13, 13}, {9, -9}, {3, -3},
                                    {-7, -13}, {-3, 11}, {15, 7},  {-11, -5}, {7, -15}, {11, 1},   {1, 3},  {-15, -11}};
inline bool cut(const Camera3D& before, const Camera3D& now) {
    if (now.shot != before.shot || now.ortho != before.ortho || now.nearPlane != before.nearPlane ||
        now.farPlane != before.farPlane)
        return true;
    const Vec3 oldRay = before.target - before.eye, newRay = now.target - now.eye;
    const float zoom = now.ortho ? now.height / before.height : now.fov / before.fov;
    return zoom < .8f || zoom > 1.25f || glm::dot(glm::normalize(oldRay), glm::normalize(newRay)) < .85f ||
           glm::dot(glm::normalize(before.up), glm::normalize(now.up)) < .85f ||
           glm::distance(before.eye, now.eye) > std::max(1.5f, .5f * glm::length(oldRay));
}
} // namespace ifscape::render::cameraHistory
