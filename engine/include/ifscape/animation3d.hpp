#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {
namespace animation {
struct ContactSpace;
struct RootCurve;
struct Rig;
}

// Keep one phase per actor. The immutable player can be shared by a crowd.
// A zero-length tick seeks without emitting events. rate may be negative.
struct AnimationTick3D {
    double phase = 0, speed = 0, rate = 1, seconds = 1. / 60;
    // Optional actual travel. Requires non-negative clip speeds in units per second.
    std::optional<double> distance = std::nullopt;
};
// Drive one bone mask at the primary player's phase but with its own mix.
// Two adjacent override layers hold the bracketing clips, not another clock.
struct AnimationBranch3D {
    double phase = 0, speed = 0;
    std::string root;
    std::vector<std::string> exclude;
    bool modelSpaceRotation = false, enabled = true;
};
struct AnimationEvent3D {
    std::string name, tag;
    double phase = 0, fraction = 0; // location on the common cycle and within this tick
};
struct AnimationFrame3D {
    double phase = 0, duration = 0;
    int cycles = 0;
    bool finished = false;
    std::vector<AnimationEvent3D> events;
    // Local to the pre-step actor. Apply through gameplay or a controller.
    bool hasRootMotion = false;
    bool hasVerticalRootMotion = false; // Y was extracted from at least one contributing clip
    Vec3 rootDelta{0};
    double yawDelta = 0;
    double stride = 0; // nominal travel per blended cycle
    // Optional contact lengths starting at the sync markers, in common phase.
    std::vector<double> stance;
};

// Samples one clip or the two adjacent speeds in a synchronized 1D blend.
// All markers and events use normalized phases. See docs/animation3d.md.
class AnimationPlayer3D {
  public:
    AnimationPlayer3D(const Context& c, const std::string& model, const Json& profile);
    AnimationFrame3D step(Mesh& mesh, const AnimationTick3D& tick) const;
    // First is zero-based. Replaces two slots atomically, or appends them.
    void syncLayers(Mesh& mesh, size_t first, const AnimationBranch3D& branch) const;
    // Sample the unique active marker without firing events or consuming root motion.
    AnimationFrame3D seekEvent(Mesh& mesh, std::string_view name, double speed = 0) const;
    size_t size() const { return clips_.size() * (sync_.size() + clips_.front().stance.size()) + events_.size(); }

  private:
    friend class MotionWarp3D;
    friend class Spring3D;
    friend struct Inertia3D;
    friend struct animation::ContactSpace;
    static const animation::Rig& source(const Context&, const std::string& model);
    struct Clip {
        std::string name;
        double speed, duration;
        std::vector<double> sync;
        std::shared_ptr<const animation::RootCurve> root;
        double strideCorrection = 0;
        std::vector<double> stance;
    };
    struct Marker {
        std::string name, tag;
        double phase, minSpeed;
    };
    std::string model_;
    bool loop_;
    std::vector<double> sync_;
    std::vector<Clip> clips_;
    std::vector<Marker> events_;
    struct Pair {
        const Clip &a, &b;
        double weight;
    };
    Pair pair(double speed) const;
    float sampleTime(const Clip& clip, double phase) const;
    double mapped(const Clip& clip, double phase) const;
};

} // namespace ifscape
