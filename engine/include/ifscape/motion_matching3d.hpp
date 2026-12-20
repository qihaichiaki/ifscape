#pragma once
#include <ifscape/animation3d.hpp>

namespace ifscape {
namespace animation {
struct MotionDatabase;
}

struct MotionJoint3D {
    Vec3 position{0}, velocity{0}; // model space, excluding root travel
};

// For a controller that owns both displacement and facing. All targets
// are expressed relative to the actor at the beginning of the query.
struct MotionGoal3D {
    Vec2 velocity{0};
    float yaw = 0;                            // desired change in degrees
    float acceleration = 30, turnSpeed = 240; // units/s^2, degrees/s
};

struct MotionQuery3D {
    Vec2 velocity{0};   // controller-accepted local XZ, units/second
    float turnRate = 0; // degrees/second, positive turns +Z towards +X
    // Three cumulative (x,z,yawDegrees) targets at the database horizons.
    // Supply either a path or a controller goal. Omitting both extrapolates
    // the instantaneous velocity and turn rate.
    std::optional<std::array<Vec3, 3>> trajectory;
    std::optional<MotionGoal3D> goal;
    // Optional post-IK observation. Order: left, right, hips.
    std::optional<std::array<MotionJoint3D, 3>> pose;
    // Optional indexed ankle correction. A zero weight discards its history.
    float contactWeight = 1;
};

struct MotionCost3D {
    double pose = 0, velocity = 0, path = 0, facing = 0;
    double total() const { return pose + velocity + path + facing; }
};

struct MotionDecision3D {
    std::string reason;
    size_t row = 0, evaluated = 0, pruned = 0;
    MotionCost3D selected;
    std::optional<MotionCost3D> continuing;
    double bias = 0;
    std::array<Vec3, 3> desired{}, matched{};
    bool observed = false;
};

struct MotionMatchFrame3D {
    std::string clip, from;
    double time = 0, phase = 0, duration = 0, elapsed = 0, rate = 1;
    bool changed = false, searched = false;
    float fadeWeight = 1;
    float strideScale = 1; // shortened step below a velocity loop's minimum playback rate
    Vec2 support{0};   // left/right confidence after transition blending
    float contactWeight = 0;
    std::array<Vec2, 2> footOffsets{Vec2(0), Vec2(0)}; // proposed model-space XZ shifts before reach limits
    Vec3 rootDelta{0}; // local recommendation, never applied automatically
    double yawDelta = 0;
    MotionDecision3D decision; // last search, also readable on skipped ticks
    // Markers crossed by playback, never by seeking to a matching row.
    // phase belongs to the authored clip. fraction spans the entire step.
    std::vector<AnimationEvent3D> events;
    size_t suppressedEvents = 0;
};

// Immutable, reusable index. Playback follows the mesh through copies and
// scene snapshots. Incoming motion owns root travel during transitions.
class MotionMatching3D {
  public:
    MotionMatching3D(const Context&, const std::string& model, const Json& index);
    MotionMatchFrame3D step(const Context&, Mesh&, const MotionQuery3D&, double seconds = 1. / 60) const;
    static std::optional<MotionMatchFrame3D> inspect(const Mesh&);
    static void reset(Mesh&);
    const std::array<float, 3>& horizons() const;
    size_t size() const;

  private:
    std::shared_ptr<const animation::MotionDatabase> data_;
};
} // namespace ifscape
