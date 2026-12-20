#include "graph_state.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::animation {
namespace {
// Integral of an exponentially decaying source velocity. Its derivative at
// the transition boundary is one, then displacement approaches this horizon.
constexpr double decay = .010;
} // namespace

float PoseDrift::progress(double seconds) {
    return float(-std::expm1(-seconds / decay));
}

void PoseDrift::measure(const LocalPose& before, const LocalPose& start, double seconds) {
    if (before.nodes.size() != start.nodes.size() || before.morphs.size() != start.morphs.size())
        throw std::invalid_argument("animation pose layout changed while measuring inertia");
    // Bound extrapolation after teleports, arbitrarily short substeps or
    // discontinuous source tracks. Scales follow the normal pose blend.
    const float ratio = seconds > 1.e-6 ? float(std::min(2., decay / seconds)) : 0.f;
    bones.clear();
    bones.reserve(start.nodes.size());
    for (size_t i = 0; i < start.nodes.size(); ++i) {
        const auto& previous = before.nodes[i];
        const auto& current = start.nodes[i];
        auto displacement = (current.translation - previous.translation) * ratio;
        const float length = glm::length(displacement);
        if (length > .09f)
            displacement *= .09f / length;
        auto prior = previous.rotation;
        if (glm::dot(prior, current.rotation) < 0)
            prior = -prior;
        // Project the quaternion difference onto the current unit tangent
        // plane. Small angular steps preserve velocity, flips saturate at
        // 0.28 radians without an acos/slerp pair on every switching joint.
        constexpr float limit = .14092189f; // tan(.28/2)
        auto tangent = (current.rotation * glm::dot(prior, current.rotation) - prior) * ratio;
        const float radius2 = glm::dot(tangent, tangent);
        if (radius2 > limit * limit)
            tangent *= limit / std::sqrt(radius2);
        bones.push_back({displacement, glm::normalize(current.rotation + tangent)});
    }
    morphs.clear();
    morphs.reserve(start.morphs.size());
    for (size_t i = 0; i < start.morphs.size(); ++i) {
        const float a = before.morphs[i], b = start.morphs[i];
        float stop = b + (b - a) * ratio;
        if (a >= 0 && a <= 1 && b >= 0 && b <= 1)
            stop = std::clamp(stop, 0.f, 1.f);
        morphs.push_back(stop - b);
    }
}

void PoseDrift::apply(LocalPose& source, float amount) const {
    for (size_t i = 0; i < bones.size(); ++i) {
        auto& joint = source.nodes[i];
        joint.translation += bones[i].translation * amount;
        // The extrapolated endpoint is on the same hemisphere, at most
        // 0.28 radians away. Interpolate this short arc without another acos.
        joint.rotation = glm::normalize(joint.rotation * (1 - amount) + bones[i].rotation * amount);
    }
    for (size_t i = 0; i < morphs.size(); ++i)
        source.morphs[i] += morphs[i] * amount;
}
} // namespace ifscape::animation
