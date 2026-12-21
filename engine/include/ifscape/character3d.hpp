#pragma once
#include <ifscape/collision3d.hpp>
#include <glm/gtc/quaternion.hpp>

namespace ifscape {
struct Controls3D {
    Vec2 move{0}; // world X,Z, clamped to the unit disk
    bool jump{}, jumpHeld=true, cancelled{};
};
struct CharacterTuning3D {
    float radius=.35f, height=1.8f, skin=.002f;
    float speed=6, accel=45, brake=56, airAccel=15, airBrake=3;
    float gravity=25, jump=8, fall=40, cut=.45f;
    float slope=48, stepHeight=.32f, snap=.18f;
    float inherit=1; // fraction of platform motion inherited on jump
    int coyote=5, buffer=6;
    uint16_t mask=0xffff;
    bool turnWithSupport = false; // rotate ground velocity before applying world-space input
    bool flatBase = false; // continue along the supporting plane at convex lips
};

// Fixed-step, upright kinematic capsule. The game owns the state and may
// bind a visual root at the feet. No rigid body or proxy object is required.
struct Character3D {
    Vec3 feet{0}, velocity{0};
    Vec3 carried{0}; // actual support motion this step, in world units
    float carriedYaw = 0; // optional facing delta about world +Y, degrees. Does not rotate input.
    std::string floorId, wallId, ceilingId;
    Vec3 floorNormal{0,1,0}, wallNormal{0};
    bool jumped{}, landed{}, stepped{}, stuck{};
    std::vector<std::string> sensors; // sorted unique IDs touched during this move, including crossings
    // Preserve these across steps together with the public pose.
    bool cutting{};
    int grace{}, queued{};
    uint64_t supportInstance{};
    Vec3 supportLocal{0}, supportWorld{0};
    std::optional<glm::quat> supportRotation;
    std::string floorMaterial;
    SurfaceMix3D floorSurface;
    bool grounded() const { return !floorId.empty(); }
    void step(Collision3D scene,const Controls3D& input,const CharacterTuning3D& tuning = {},
              std::string_view ignore = {});
};
} // namespace ifscape
