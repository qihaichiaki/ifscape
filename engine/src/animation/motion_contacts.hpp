#pragma once
#include <ifscape/motion_matching3d.hpp>

namespace ifscape::animation {
struct GraphState;
struct MotionFeet {
    struct Binding {
        std::string ankle, point, hip, knee;
        float sole = 0;
    };
    std::array<Binding, 2> legs;
    float lead = 0, maxShift = 0;
    bool settle = false;
};

// The sparse plan is advanced by the simulation. Evaluating a socket, an
// animated LOD, a shadow or the main pose never advances it a second time.
struct MotionCorrection {
    struct Foot {
        Vec3 captured{0}, authored{0}, target{0};
        Vec2 shift{0};
        Vec3 start{0};
        float delay = 0, duration = 0, lift = 0;
        bool resume = false;
    };
    std::shared_ptr<const MotionFeet> profile;
    std::array<Foot, 2> legs;
    bool transition = false;
    float weight = 0;
};
void planContacts(GraphState& state, const MotionQuery3D& query, double seconds);
} // namespace ifscape::animation
