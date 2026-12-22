#pragma once
#include <Jolt/Jolt.h>
#include <glm/gtc/quaternion.hpp>

namespace ifscape::jolt {
// Call before constructing a world or any object that uses Jolt allocation.
void initialize();
inline JPH::Vec3 toJolt(glm::vec3 v) { return JPH::Vec3(v.x, v.y, v.z); }
inline JPH::Quat toJolt(glm::quat q) { return JPH::Quat(q.x, q.y, q.z, q.w); }
inline glm::vec3 fromJolt(JPH::Vec3Arg v) { return {v.GetX(), v.GetY(), v.GetZ()}; }
inline glm::quat fromJolt(JPH::QuatArg q) { return {q.GetW(), q.GetX(), q.GetY(), q.GetZ()}; }
} // namespace ifscape::jolt
