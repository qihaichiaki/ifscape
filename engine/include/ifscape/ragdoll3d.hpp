#pragma once
#include <ifscape/ifscape.hpp>
#include <span>

namespace ifscape {
// World-space statistics are unblended. Add offset to the visual root and
// append constraints to the same unmodified pose that was sampled.
struct RagdollFrame3D {
    Vec3 pivot{0}, velocity{0}, offset{0};
    float speed = 0, separation = 0; // fastest body (m/s), largest joint gap (m)
    std::vector<PoseConstraint3D> constraints;
};
struct RagdollRecovery3D {
    std::string clip;
    Vec3 position{0};
    float yaw = 0, duration = 0, error = 0;
};

// Own one per active character. The world owns the generated root bodies
// until reset/release or destruction of the original actor. No raw rig,
// entity or solver pointers survive a call.
class Ragdoll3D {
  public:
    Ragdoll3D();
    ~Ragdoll3D();
    Ragdoll3D(const Ragdoll3D&) = delete;
    Ragdoll3D& operator=(const Ragdoll3D&) = delete;

    // Capture the current glTF pose. Bodies inherit a world-space velocity.
    void start(Context&, const std::string& actor, const Json& profile, Vec3 velocity = {});
    bool owns(const World&) const;
    bool active() const;
    // Bone names map to ordinary Body3D IDs. Use World::impulse3D etc.
    const std::map<std::string, std::string>& bodies() const;

    // Once before the fixed simulation, after restoring the animator's
    // unmodified base. Pinned roots and powered joints track that pose.
    void drive(Context&) const;
    // After physics. weight=0 returns the animator, weight=1 the simulation.
    // After release, supply the landing clip during a cross-fade to its
    // paused first frame. Its fixed goal avoids flipping near half-turns.
    RagdollFrame3D pose(const Context&, float weight = 1, const std::string& recovery = {}) const;
    // Fit a recovery clip's first pose to the active or released skeleton.
    // Returns a suggested upright world transform. Check support and clearance
    // in gameplay before actually placing the character.
    RagdollRecovery3D align(const Context&, std::span<const std::string> clips) const;
    // Remove the bodies and retain their final world pose for blending.
    void release(World&);
    // Discard both the simulation and the recovery pose.
    void reset(World&);

  private:
    struct State;
    std::unique_ptr<State> state_;
};
} // namespace ifscape
