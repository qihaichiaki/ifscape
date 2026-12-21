#pragma once
#include <ifscape/ifscape.hpp>
#include <span>

namespace ifscape {
// Small-angle heave, pitch and roll around the equilibrium waterline.
// Gameplay supplies XZ and heading (e.g. from a mooring or a path).
struct Hull3D {
    Vec2 size{1.6f, 4.f};           // beam and length at the waterline, metres
    float mass = 260.f;             // effective displacement, kg
    float draft = .22f;             // displacement / effective waterplane area, metres
    Vec2 stability{5.f, 1.f};       // longitudinal and transverse metacentric heights
    Vec3 damping{.42f, .48f, .36f}; // pitch / heave / roll damping ratios
    float radius = .24f;            // wave smoothing per sample, metres
    float limit = 12.f;             // maximum pitch or roll, degrees
};

struct DeckLoad3D {
    Vec2 at{0};        // application point, world XZ
    float mass = 0;    // supported mass, kg
    float impulse = 0; // extra vertical momentum for this tick only, N s, positive down
};

struct Buoyancy3D {
    Vec3 pose{0}, rate{0}; // local pitch (deg), waterline Y (m), local roll (deg), and their rates
    bool ready = false;
    unsigned pool = 0;
    void step(const Ocean&, double time, Vec2 center, float yaw, const Hull3D&, std::span<const DeckLoad3D> loads = {});
    Vec3 rotation(float yaw) const; // convert local heel and trim to Transform::rotation
};
} // namespace ifscape
