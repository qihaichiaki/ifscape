#pragma once
#include <ifscape/ifscape.hpp>
#include <functional>
#include <span>

namespace ifscape {

// Optional forecast of the sole centre at two consecutive contacts of ONE
// foot, in world XZ. Keep swing at 0 throughout stance, then advance to 1.
struct FootStride3D {
    Vec2 from{0}, to{0};
    float swing=0;
    float margin=0; // extra room between the sole and a discrete riser, in world metres
};

// A sampled chain in world space. The side vector extends from the sole's
// centreline to one edge. The toe may bend independently of the ankle.
struct FootPose3D {
    std::string ankle;
    Vec3 hip{0}, knee{0}, joint{0}, heel{0}, ball{0}, tip{0}, side{0};
    std::optional<FootStride3D> stride;
    float plant = 0; // 1 holds the ball of this foot at its planted world XZ
    float align = 0; // 1 adds the slope's tilt to the authored orientation
    Vec3 upInAnkle{0, 1, 0}; // world up in ankle-local space, only needed for alignment
    float clearance = 0;     // minimum vertical gap above the sampled surface, world units
    std::string hipNode, kneeNode; // optional for a manually sampled direct chain
};

// A narrow contact band relative to each point of the solved sole.
// above allows small penetrations and below tolerates a slightly raised sole.
struct FootContactQuery3D {
    float above = .05f, below = .035f, slope = 48;
    uint16_t mask = 0xffff;
    bool edges = false; // include both sides of the same support patches used by Footing3D
};

struct FootContact3D {
    Hit hit;                     // current world-space surface, including triangle and material when available
    std::string_view probe;      // ball, heel or tip
    Vec3 sole{0}, localPoint{0}; // world probe and hit point in the support entity's local space
    float gap = 0;               // signed vertical distance from the surface, in world units
};

// Model-specific measurements in joint-local coordinates. With no toe
// node the tip, like the heel and ball, is relative to the ankle.
struct Foot3D {
    std::string hip, knee, ankle, toe;
    Vec3 heel{0,-.08f,-.06f}, ball{0,-.08f,.13f}, tip{0,-.08f,.21f};
    float halfWidth=.05f; // ankle-local X
    std::optional<FootStride3D> stride;
    float plant = 0;
    float align = 0;
    float clearance = 0; // fade in during swing and return to zero before support
    FootPose3D sample(const Context& context,const std::string& id) const;
    // Call on a marker after applying the current tick's layers, foot
    // placement and constraints. Only the ankle and optional toe are read.
    std::optional<FootContact3D> contact(const Context&, const std::string& id,
                                         const FootContactQuery3D& query = {}) const;
};

// Per-actor transient state. Use Footing3D::carry with a moving support.
// Clear locks after teleport or rig replacement. On takeoff keep passing
// them with airborne=true to release any residual shift at lockSpeed.
struct FootLock3D {
    std::string ankle;
    Vec2 position{0}, shift{0}; // last corrected ball and correction, world XZ
    std::optional<Vec2> heel{}; // world XZ for transferring an existing nearPlant lock through heel roll
    bool swing = false; // carry the previous stride inset without anchoring a foot in mid-air
    std::optional<float> lift{}; // ankle correction relative to the incoming animation on stairs
    Vec2 shiftVelocity{0}; // world XZ correction rate carried into toe-off
    std::optional<Vec2> tip{}; // world XZ of the last supported toe for rolling pivots
};

// Bend a straight +Z stride along an osculating circle in the ground
// plane. The caller smooths the signed curvature (radians/metre) and
// the direction of travel relative to the visual model (degrees).
struct FootArc3D {
    float curvature = 0, heading = 0;
    float maxYaw = 24, maxOffset = .18f; // degrees and world metres
};

struct FootingTuning3D {
    // Distances in world units. The visual root is at floor level unless
    // floorOffset is set (negative for an actor centred above the floor).
    float floorOffset=0, above=.34f, below=.42f, slope=48;
    float maxShift=.22f, maxLift=.28f, maxDrop=.12f, dropSpeed=1.5f;
    float softness=.001f; // reach softness in model units
    uint16_t mask=0xffff;
    float lockSpeed = 1.2f; // world units/second for engaging or releasing a plant
    float nearPlant = 0;    // infer stance near the floor and carry it onto the heel when the ball lifts
    float minStance = 0;    // limit inward lock correction, in world units along the model's X axis
    Vec3 velocity{0};       // actual world velocity relative to the support, horizontal components only
    bool airborne = false;  // release plants at lockSpeed, clear obstacles without lowering the root or feet
    Vec2 treadAxis{0};      // direction across flat tread edges for unplanned steps (XZ, zero disables)
    float releaseTime = 0;  // seconds to remove 90% of a stationary XZ correction after toe-off
    std::optional<FootArc3D> arc{}; // applied to the stride before planting, only on the ground
    float toeRoll = 0; // share of near-floor support transferred from the ball to a loaded toe
};

// Retain one per actor. Start each fixed tick with the uncorrected root
// and pose. Apply the returned drop along world -Y to the visual only, then
// append these constraints. The solver never mutates the world or controller.
struct Footing3D {
    using Ground=std::function<std::optional<float>(Vec2)>; // world XZ -> world Y
    float drop=0;
    std::vector<PoseConstraint3D> constraints;
    std::vector<FootLock3D> locks;
    // A new actor starts on the first valid support. Keep this state
    // through jumps and temporary misses. Assign {} after teleportation.
    bool placed = false;
    // Before step/solve, move active world-space locks with the support.
    // Pass last tick's feet, then Character3D::carried and carriedYaw.
    void carry(Vec3 from, Vec3 travel, float yaw = 0);
    void step(const Context&,const std::string& id,std::span<const Foot3D> feet,
              const FootingTuning3D& tuning={});
    void solve(Mat4 model,std::span<const FootPose3D> feet,const Ground& ground,
               const FootingTuning3D& tuning={});
};

} // namespace ifscape
