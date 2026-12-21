#pragma once
#include "animation/rig.hpp"
#include <functional>
#include <unordered_map>

namespace ifscape::render {
// Two solved samples, owned by a view. Never write an intermediate value
// back to the animation player, a spring, a socket or the simulation clock.
class Presentation {
    struct Body {
        Mat4 previous{1}, current{1};
        uint64_t tick{};
        bool pair{};
    };
    struct Actor {
        const animation::Rig* rig{};
        std::vector<Mat4> from, to;
        std::vector<float> fromWeights, toWeights;
        animation::Pose result;
        uint64_t tick{};
        bool pair{};
        void store(const animation::Pose&);
    };
    struct Sample {
        Camera3D camera;
        double time{};
        uint64_t tick{};
    } before_, now_;
    std::unordered_map<uint64_t, Body> bodies_;
    std::map<std::pair<uint64_t, bool>, Actor> actors_;
    animation::PoseWorkspace catchupWorkspace_;
    animation::Pose catchupPose_;
    const Context* context_{};
    size_t remaining_{};
    float weight_{1};

  public:
    Camera3D camera;
    double time{};
    float delay{}; // fractions of a simulation tick
    bool active() const { return context_ != nullptr; }
    void reset();
    using LoadedRig = std::function<const animation::Rig*(const std::string&)>;
    void retainPrevious(const Context&, const LoadedRig&);
    void begin(const Context&, float fraction);
    Mat4 object(uint64_t instance, const Mat4& current);
    const animation::Pose& pose(uint64_t instance, bool distant, const animation::Rig&, const animation::Pose&);
    float rewind(const Particle& p) const { return std::min(p.age, delay / 60.f); }
};
} // namespace ifscape::render
