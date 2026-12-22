#pragma once
#include <ifscape/spring3d.hpp>
#include <glm/gtc/quaternion.hpp>

namespace ifscape::articulation {
// World-aligned, relative to the moving actor origin. All lengths in this
// private simulation use the same authoring unit, including shape inertia.
struct Frame {
    Vec3 center{0};
    glm::quat rotation{1, 0, 0, 0};
};
struct Body {
    Frame bind;
    unsigned mode{}, shape{}, group{}, mask{};
    Vec3 size{0};
    float mass{}, drag{}, spin{}, friction{}, restitution{}, wind{};
};
struct Joint {
    Frame bind;
    unsigned a{}, b{}, iterations{}, priority{};
    Vec3 minTravel{}, maxTravel{}, minAngle{}, maxAngle{}, spring{}, torque{};
};
struct Settings {
    std::vector<Body> bodies;
    std::vector<Joint> joints;
    Vec3 gravity{0};
    unsigned substeps{}, iterations{}, warmup{};
};
struct History {
    std::vector<Frame> targets, solved;
    std::string snapshot;
    // Checkpoint numbers are private to one profile, never actor addresses.
    uint64_t checkpoint{};
    Vec3 origin{0}, velocity{0};
};
// Optional contacts on a skinned surface finer than the authored
// colliders. Inputs use the translating frame and simulation units.
struct MotionSample {
    Frame pose;
    Vec3 velocity{}, spin{};
};
struct Pressure {
    size_t body{};
    Vec3 point{}, separation{}, velocity{};
    float friction{}, share{1};
};
struct Surface {
    virtual ~Surface() = default;
    float frequency{};
    std::vector<Pressure> pressures;
    virtual void sample(std::span<const MotionSample> state, float t, float fraction, float h,
                        SpringReport3D& report) = 0;
};
class Solver {
  public:
    virtual ~Solver() = default;
    virtual void step(History& now, const History* before, Vec3 origin, float metres, const SpringTick3D& tick,
                      SpringReport3D& report, Surface* surface = nullptr) = 0;
};
std::unique_ptr<Solver> create(Settings settings);
} // namespace ifscape::articulation
