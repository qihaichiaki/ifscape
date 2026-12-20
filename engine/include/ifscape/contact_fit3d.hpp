#pragma once
#include <ifscape/ifscape.hpp>
#include <span>
#include <variant>

namespace ifscape {
// A two-bone reach ending at node. World-space target and optional elbow
// hint. Offset belongs to node, or to its animated descendant point.
struct ContactTarget3D {
    std::string node;
    Vec3 target{0};
    std::string point;
    Vec3 offset{0};
    float weight = 1, drive = 1; // drive only scales this contact's influence on the visual root
    std::optional<Vec3> pole;
    std::string root, joint; // optional reach pivots, e.g. upper arm and forearm across twist bones
};

struct ContactTuning3D {
    float maxShift = .12f;        // world distance from the uncorrected body
    std::optional<float> maxStep; // optional world distance from the previous shift
};

// Reusable result for one actor. Supply the unshifted world transform and
// original pose each tick. Apply shift to the visual only, then append the
// reach constraints. No controller movement, root-motion edits or raycasts.
struct ContactFit3D {
    Vec3 shift{0};           // world-space visual displacement, also history for maxStep
    bool limited = false;    // shift budget or reach exceeded
    std::vector<float> gaps; // world-space length deficits before weight blending, in input order
    std::vector<PoseConstraint3D> constraints;
    void step(const Context&, const std::string& actor, std::span<const ContactTarget3D>,
              const ContactTuning3D& tuning = {});
};

// Two different actors, one shared grip. Apply footing and any body
// corrections first. Each actor may have a different uniform world scale.
struct ContactEnd3D {
    std::string actor, node, point;
    Vec3 offset{0};           // local to point, or node when point is empty
    std::optional<Vec3> pole; // world-space bend hint
    std::string root, joint;  // optional reach pivots, shared with contactApproach3D
};
struct ContactPairTuning3D {
    float weight = 1;           // fades both constraints
    float bias = .5f;           // 0 prefers the first authored contact, 1 the second
    Vec3 span{0};               // desired world vector from the first grip to the second
    std::optional<Vec3> center; // override the preferred world midpoint
    float softness = 0;         // ease into a tangent grip over this much world-space overlap
};
struct ContactPair3D {
    // Append one reach to each actor. No root displacement, pose mutation
    // or time advancement. Diagnostics refer to full weight.
    PoseConstraint3D first, second;
    Vec3 center{0};                // midpoint of the two fitted contacts
    float initialGap = 0, gap = 0; // world-space span error before/after fitting
    bool limited = false;          // no common reachable center
    void step(const Context&, const ContactEnd3D&, const ContactEnd3D&, const ContactPairTuning3D& = {});
};

// Optional detached pose uses the actor's model and world transform.
// The query never edits the live actors or their attachments.
struct ContactSample3D {
    ContactEnd3D grip;
    const Mesh* pose = nullptr;
};
struct ContactApproachTuning3D {
    std::optional<float> yaw;    // world +Y degrees, default turns the authored grip towards its goal
    std::optional<float> height; // proposed world root Y, default current Y
    float reserve = 0;           // world distance to leave before full extension
    Vec3 span{0};                // desired world vector from mover grip to target
};
struct ContactApproach3D {
    Vec3 position{0}, nearest{0};                // closest to the authored contact, or least horizontal travel
    float yaw = 0, turn = 0;                     // final world heading and relative turn
    float correction = 0, nearestCorrection = 0; // remaining authored grip error before IK at each stance
    float initialGap = 0;                        // physical deficit at the current transform
    float shortfall = 0;                         // vertical deficit including reserve after horizontal alignment
    bool limited = false;
    void step(const Context&, const ContactSample3D&, const std::variant<Vec3, ContactSample3D>& target,
              const ContactApproachTuning3D& = {});
};
} // namespace ifscape
