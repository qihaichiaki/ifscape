#include "drive_mass.hpp"
#include "jolt.hpp"
#include <Jolt/Math/DynMatrix.h>
#include <Jolt/Math/GaussianElimination.h>
#include <stdexcept>

namespace ifscape::articulation {
void solveDriveMass(std::span<MotorSample> samples, float h, std::span<glm::mat3> inverse) {
    jolt::initialize();
    struct Axis {
        int link;
        Vec3 local, world;
    };
    std::vector<Axis> axes;
    const auto count = samples.size();
    axes.reserve(3 * count);
    for (size_t i = 0; i < count; ++i) {
        auto& s = samples[i];
        const auto& d = *s.motor;
        const auto add = [&](Vec3 a) { axes.push_back({int(i), a, s.pivot.rotation * a}); };
        if (d.hinge) {
            add(d.axis);
        } else if (d.axis == Vec3(0)) {
            for (int k = 0; k < 3; ++k)
                add(glm::mat3(1)[k]);
        } else {
            const auto tangent = jolt::fromJolt(jolt::toJolt(d.axis).GetNormalizedPerpendicular());
            add(tangent);
            add(glm::cross(d.axis, tangent));
        }
        s.prediction = Vec3(0);
    }

    // The active chains are short. Form M from each link's translational
    // and rotational Jacobians, including the off-diagonal blocks between
    // joints. The prescribed motion is the moving reference, not a force.
    const auto n = unsigned(axes.size());
    JPH::DynMatrix m(n, n), answer(n, n + 1);
    for (unsigned i = 0; i < n; ++i)
        for (unsigned j = 0; j < n; ++j) {
            m(i, j) = 0;
            answer(i, j) = float(i == j);
        }
    struct ParticleAxis {
        unsigned index;
        Vec3 linear;
    };
    std::vector<ParticleAxis> active;
    active.reserve(n);
    for (int k = 0; k < int(count); ++k) {
        const auto& s = samples[k];
        const auto& link = *s.motor;
        const float theta = glm::length(s.angle);
        const auto offset = theta > 1.e-9f ? glm::angleAxis(theta, s.angle / theta) * link.center : link.center;
        const auto center = s.pivot.center + s.pivot.rotation * offset;
        active.clear();
        for (int p = k; p >= 0; p = samples[p].motor->parent)
            for (unsigned i = 0; i < n; ++i)
                if (axes[i].link == p)
                    active.push_back({i, glm::cross(axes[i].world, center - samples[p].pivot.center)});
        for (auto [i, a] : active)
            for (auto [j, b] : active)
                m(i, j) += link.inertia * glm::dot(axes[i].world, axes[j].world) + link.mass * glm::dot(a, b);
    }

    // (M + h D + h^2 K) v' = M v - h K q + pending impulse
    // Scale gains by the current diagonal, but retain the full coupling.
    // Solve simultaneously for the free velocity and the impulse response.
    for (unsigned i = 0; i < n; ++i) {
        const auto& s = samples[axes[i].link];
        const auto& d = *s.motor;
        const auto wk = h * d.omega;
        const auto spring = wk * d.omega * m(i, i);
        float rhs = glm::dot(axes[i].local, s.impulse - spring * s.angle);
        for (unsigned j = 0; j < n; ++j)
            rhs += m(i, j) * glm::dot(axes[j].local, samples[axes[j].link].velocity);
        answer(i, n) = rhs;
        m(i, i) *= 1 + wk * (2 * d.damping + wk);
    }
    if (!JPH::GaussianElimination(m, answer))
        throw std::runtime_error("rigidRig singular joint inertia");
    std::fill(inverse.begin(), inverse.end(), glm::mat3(0));
    for (unsigned i = 0; i < n; ++i) {
        const auto& a = axes[i];
        samples[a.link].prediction += a.local * answer(i, n);
        for (unsigned j = 0; j < n; ++j) {
            const auto& b = axes[j];
            inverse[a.link * count + b.link] += glm::outerProduct(a.local, b.local) * answer(i, j);
        }
    }
}
} // namespace ifscape::articulation
