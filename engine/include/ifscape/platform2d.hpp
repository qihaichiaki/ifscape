#pragma once

// Optional fixed-step 2D gameplay helpers. Positions are top-left logical
// pixels with +Y down. All velocities are pixels/second. No physics world
// registrations or implicit clocks: the caller owns every persistent value.
#include <ifscape/ifscape.hpp>
#include <span>

namespace ifscape {
struct Bounds2D {
    double x{}, y{}, w{}, h{};
};
struct Platform2D {
    std::string id;
    Bounds2D box;             // at the END of the step
    double dx{}, dy{};        // displacement since the preceding step
    bool oneWay{};            // only the top face blocks
};
struct Contacts2D {
    std::string floorId, leftId, rightId, ceilingId;
    bool oneWayFloor{};         // every supporting top face is one-way
    // One-way tops crossed from below and exactly flush at step end.
    // They do not provide support at the start of the next step.
    std::vector<std::string> passing;
    bool grounded() const { return !floorId.empty(); }
};
struct Impacts2D {
    std::string floorId, leftId, rightId, ceilingId; // first block on each side during the sweep
};
struct Motion2D {
    Bounds2D box;
    Contacts2D contacts;       // touching at rest after the move
    bool blockedX{}, blockedY{}, stuck{};
    double correction{};      // signed horizontal jump correction
    Impacts2D hits;
};
// Sweep relative to moving solids. dx,dy are displacements, including any
// desired carry. This low-level query does not add gravity or carry.
Motion2D move2D(Bounds2D box, double dx, double dy, std::span<const Platform2D> solids);

struct Controls2D {
    bool left{}, right{}, up{}, down{}, jump{}, jumpHeld{}, dash{}, cancelled{};
    bool drop{};                // explicit press, independent of dash direction
};
struct PlatformTuning {
    double speed = 240, accel = 2400, brake = 3000, airAccel = 1600, airBrake = 900;
    double gravity = 1500, fall = 700, jump = 500, cut = .45;
    int coyote = 6, buffer = 6;
    double wallSlide{}, wallJump{};
    int wallLock = 6;
    double dashSpeed{};
    int dashSteps = 9;
    double dashEnd = .35;
    int corner{};
    double inherit{};
    // Both must be positive. A recent, still reachable side contact is required.
    int wallGrace{};
    double wallReach{};
    int dashBuffer{};  // only accept a queued press if charge is already available
    double dropSpeed{}; // downwards velocity before gravity, 0 disables
};
struct Platformer {
    Bounds2D box;
    double vx{}, vy{};
    int face = 1;
    int grace{}, queued{}, dashLeft{}, lockLeft{};
    bool dashReady = true, cutting{};
    Contacts2D contacts;
    bool jumped{}, landed{}, dashed{}, canceled{}, stuck{};
    double correction{};
    std::string reason;
    int wallLeft{}, wallSide{};
    std::string wallId;
    bool wallAssisted{};
    int dashQueued{}, queuedDashX{}, queuedDashY{};
    bool dashBuffered{};
    bool dropped{};
    std::string dropId;
    Impacts2D hits;
    // Consume exactly one 1/60 s step. Reconstruct from a fresh box to retry.
    void step(const Controls2D& input, std::span<const Platform2D> solids,
              const PlatformTuning& tuning = {});
};

struct ClipMarker {
    int step{};
    std::string name;
};
struct Clip2D {
    int first{}, frames = 1, steps = 1; // atlas index, frame count, ticks/frame
    bool loop = true;
    std::vector<ClipMarker> events;
};
struct ClipPlayer {
    std::string name;
    int frame{}, step{};
    uint64_t cycle{};
    bool done{}, pending{};
    std::vector<std::string> events; // just this call, in crossing order
    void advance(std::string_view action, const Clip2D& clip, int ticks = 1,
                 bool restart = false);
};
struct Follow2D {
    double smooth = .14, deadX{}, deadY{}, leadX{}, leadY{}, zoom = 1;
    bool snap{};
};
// The optional previous view is a camera center, not a world origin.
Camera2D follow2D(const std::optional<Camera2D>& previous, Vec2 target, Vec2 viewport,
                  Bounds2D room, const Follow2D& options = {});
} // namespace ifscape
