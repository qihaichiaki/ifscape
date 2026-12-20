#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {
// One non-looping action. Keep target and optional absolute yaw in the
// actor's model frame at phase zero. from/to are normalized clip phases.
struct MotionWarpQuery3D {
    double from = 0, to = 0;
    Vec3 target{0};
    std::optional<double> yaw;
};

struct MotionWarpFrame3D {
    // Consume these two *instead of* the player's original root deltas.
    // They are relative to the pre-step actor. Gameplay owns collision.
    Vec3 rootDelta{0};
    double yawDelta = 0;
    // Diagnostic points in the phase-zero frame. Position/yaw describe
    // the intended root at 'to'. Contact and residual refer to the marker.
    Vec3 position{0}, source{0}, contact{0}, residual{0};
    double yaw = 0, weight = 0, yawResidual = 0;
    double supportScale = 1; // fraction of the correction left by the planted-leg reach test
    bool crossed = false, limited = false;
};

// Compile the marker pose and progress curve once per model/profile.
// Sampling never advances playback or moves an entity. A single immutable
// plan can serve a crowd with independent targets, clocks and controllers.
class MotionWarp3D {
  public:
    MotionWarp3D(const Context&, const std::string& model, const Json& profile);
    MotionWarpFrame3D sample(const MotionWarpQuery3D&) const;
    size_t size() const;

  private:
    struct Plan;
    std::shared_ptr<const Plan> plan_;
};
} // namespace ifscape
