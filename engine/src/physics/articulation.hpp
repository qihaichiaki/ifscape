#pragma once
#include "part_filter.hpp"
#include <ifscape/spring3d.hpp>
#include <glm/gtc/quaternion.hpp>
#include <optional>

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
    PartFilter filter;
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
    uint32_t disabledParts{};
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
// A paired skin contact has a single moving point on each surface.
// Coefficients of the two skins have opposite signs. A kinematic share
// contributes to closing speed but has zero inverse mass.
struct SkinPair {
    size_t first{}, count{};
    Vec3 point{}, normal{}, closing{};
    float depth{}, friction{}, stiffness{}, dissipation{};
    size_t tracked{size_t(-1)};
};
struct SkinShare {
    size_t body{};
    float weight{};
    // A receiver of a partial rotation grant has a non-rigid point
    // Jacobian. For a direct bone use the ordinary r x (weight p).
    std::optional<glm::mat3> torque;
};
// A prescribed skin boundary can optionally have finite rotational inertia.
// The contact point Jacobian is shared by both sides of each impulse.
struct Boundary {
    virtual ~Boundary() = default;
    virtual float inverseMass(size_t body, Vec3 axis) const = 0;
    virtual Vec3 velocityChange(size_t body) const = 0;
    virtual bool apply(size_t body, Vec3 impulse) = 0;
    virtual bool tracks(size_t body) const = 0;
    virtual void solved(size_t body, Vec3 center, Vec3 impulse, Vec3 angular) = 0;
    virtual void finish(SpringReport3D& report) = 0;
    virtual Frame transfer(size_t body, Frame target) const = 0;
};
struct Surface {
    Boundary* boundary{};
    virtual ~Surface() = default;
    float frequency{};
    std::vector<Pressure> pressures;
    std::vector<SkinPair> pairs;
    std::vector<SkinShare> shares;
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
