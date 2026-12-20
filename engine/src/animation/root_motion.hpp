#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape::animation {

// XZ translation followed by the yaw of the actor's new basis, in degrees.
// A * B applies B in A's local frame. Positive yaw turns +Z towards +X.
struct Planar {
    double x{}, z{}, yaw{};
    Planar operator*(Planar local) const;
    Planar inverse() const;
    Planar repeat(int cycles) const;
    Planar mix(Planar other, double t) const;
};

struct RootCurve {
    struct Key {
        double phase;
        Planar pose;
    };
    std::vector<Key> keys;
    // Version 2 adds one height per key. Ordinary planar clips retain the
    // original compact key array and allocate no height samples.
    std::vector<double> heights;
    // The mapped common cycle can begin anywhere and cross the source seam.
    Planar sample(double phase) const;
    double height(double phase) const;
    static std::shared_ptr<const RootCurve> read(const char* extras, const std::string& clip);
};
} // namespace ifscape::animation
