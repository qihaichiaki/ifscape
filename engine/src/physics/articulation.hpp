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
    unsigned a{}, b{}, iterations{};
    Vec3 minTravel{}, maxTravel{}, minAngle{}, maxAngle{}, spring{}, torque{};
};
struct Settings {
    std::vector<Body> bodies;
    std::vector<Joint> joints;
    Vec3 gravity{0};
    Vec3 inertia{1};
    unsigned substeps{}, iterations{}, warmup{};
};
struct History {
    std::vector<Frame> targets, solved;
    std::string snapshot;
    Vec3 origin{0}, velocity{0};
};
class Solver {
  public:
    virtual ~Solver() = default;
    virtual void step(History& now, const History* before, Vec3 origin, float metres, const SpringTick3D& tick,
                      SpringReport3D& report) = 0;
};
std::unique_ptr<Solver> create(Settings settings);
} // namespace ifscape::articulation
