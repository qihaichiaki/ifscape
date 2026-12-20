#pragma once
#include <ifscape/ifscape.hpp>
#include <span>

namespace ifscape {
// Supply one contiguous direction of influence, from an ancestor toward its
// descendants. Intermediate bones can be omitted. A single link is valid.
struct ReactionLink3D {
    std::string node;
    float inertia = 1;   // effective rotational inertia, kg m^2
    float frequency = 3; // natural frequency in Hz
    float limit = 12;    // soft limit of this joint's correction in degrees
};

struct ReactionHit3D {
    Vec3 point{0};   // world position in metres
    Vec3 impulse{0}; // world impulse in N s, pointing into the character
};

// Own one per independent chain. Advance with this step's impacts, then
// append the returned rotations to the mesh, before any aiming or reach IK.
// The actor, playback, hit resolution and body velocities are never mutated.
struct Reaction3D {
    struct Joint {
        std::string node;
        glm::dvec3 angle{0}, velocity{0}; // model-space spring, degrees and degrees/s
    };
    std::vector<Joint> joints; // empty when at rest
    std::vector<PoseConstraint3D> constraints;
    void step(const Context&, const std::string& actor, std::span<const ReactionLink3D> chain,
              std::span<const ReactionHit3D> hits = {}, double seconds = 1. / 60);
};
} // namespace ifscape
