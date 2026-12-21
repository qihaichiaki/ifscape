#include "spring.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::animation {
namespace {
using Attachment = SpringPose::Attachment;

Vec3 limited(Vec3 v, float maximum) {
    const float magnitude = glm::length(v);
    if (!std::isfinite(magnitude))
        throw std::invalid_argument("spring3D non-finite mount input");
    return magnitude > maximum ? v * (maximum / magnitude) : v;
}

// Shortest logarithm, radians. Sign changes in a sampled quaternion have no
// physical meaning, including at the boundary of a looping animation clip.
Vec3 difference(glm::quat q) {
    if (q.w < 0)
        q = -q;
    const Vec3 v(q.x, q.y, q.z);
    const float r = glm::length(v);
    return v * (r > 1.e-6f ? 2.f * std::atan2(r, q.w) / r : 2.f);
}

struct Drive {
    float scale;
    Vec3 linear{0}, angular{0};
};

Drive prepare(Attachment& current, const Attachment* previous, const SpringProfile::Mount& m, const Mat4& node,
              const glm::quat& rotation, float scale, Vec3 delta, float seconds) {
    const glm::mat3 axes(node);
    const float size = glm::length(axes[0]);
    if (!(size > 1.e-6f && size < 1.e6f))
        throw std::invalid_argument("spring3D collapsed mount transform");
    const auto basis = axes / size;
    const auto q = glm::normalize(glm::quat_cast(basis));
    const auto ortho = glm::mat3_cast(q);
    for (int i = 0; i < 3; ++i)
        if (!(glm::length(ortho[i] - basis[i]) < .001f))
            throw std::invalid_argument("spring3D mount requires a positive uniform joint scale");
    current.pivot = rotation * (scale * Vec3(node * Vec4(m.anchor, 1)));
    if (!(glm::length(current.pivot) < 1.e6f))
        throw std::invalid_argument("spring3D invalid mount position");
    const auto joint = rotation * q;
    current.frame = glm::normalize(joint * m.frame);
    Drive drive{size * scale};
    if (!previous)
        return drive;

    const auto& old = *previous;
    const auto interval = std::max(seconds, 1.e-8f);
    const float memory = m.velocityHalfLife > 0 ? std::exp2(-seconds / m.velocityHalfLife) : 0;
    current.linear = glm::mix(limited((current.pivot - old.pivot + delta) / interval, 40), old.linear, memory);
    current.angular = glm::mix(limited(difference(current.frame * glm::conjugate(old.frame)) / interval, 60),
                               old.angular, memory);
    current.shift = old.shift;
    current.angle = old.angle;
    current.velocity = old.velocity;
    current.spin = old.spin;

    // Express both accelerations in world axes. The offset mass contributes
    // tangential and centripetal acceleration to translation. Torque about
    // the pivot uses only the base acceleration to avoid counting spin twice.
    const Vec3 arm = joint * (drive.scale * m.center);
    const float r = drive.scale * m.radius;
    const Vec3 a = (current.linear - old.linear) / interval;
    const Vec3 alpha = (current.angular - old.angular) / interval;
    const Vec3 centripetal = glm::cross(current.angular, glm::cross(current.angular, arm));
    drive.linear = limited(-m.inertia * (a + glm::cross(alpha, arm) + centripetal), 2500);
    drive.angular = limited(-m.angularInertia * (alpha + glm::cross(arm, a) / (r * r + glm::dot(arm, arm))), 20000);
    return drive;
}

// Implicit spring in the instantaneous material frame. Progressive stiffness
// in the last third of the available stroke seats the mass softly. A locked
// axis transmits no displacement. At a stop remove only outward velocity.
void integrate(Vec3& displacement, Vec3& speed, Vec3 force, const glm::quat& frame, Vec3 bounds, Vec3 omega,
               float damping, float h) {
    Vec3 x = glm::conjugate(frame) * displacement;
    Vec3 v = glm::conjugate(frame) * speed;
    const Vec3 a = glm::conjugate(frame) * force;
    for (int i = 0; i < 3; ++i) {
        if (bounds[i] <= 0) {
            x[i] = v[i] = 0;
            continue;
        }
        const float edge = std::clamp(3 * std::abs(x[i]) / bounds[i] - 2, 0.f, 1.f);
        const float w = omega[i] * (1 + 1.5f * edge * edge);
        v[i] = (v[i] + h * (a[i] - w * w * x[i])) / (1 + h * w * (2 * (damping + .5f * edge) + h * w));
        x[i] += h * v[i];
        if (std::abs(x[i]) > bounds[i]) {
            x[i] = std::copysign(bounds[i], x[i]);
            if (x[i] * v[i] > 0)
                v[i] = 0;
        }
    }
    displacement = frame * x;
    speed = frame * v;
}

// A pair shares only the difference in secondary motion. Never pull on the
// original animation (e.g. two independent limbs) or damp a common impact.
void connect(Vec3 delta, Vec3& va, Vec3& vb, float omega, float damping, float h) {
    const Vec3 before = vb - va;
    const Vec3 after = (before - (h * omega * omega) * delta) / (1 + h * omega * (2 * damping + h * omega));
    const Vec3 impulse = .5f * (after - before);
    va -= impulse;
    vb += impulse;
}
} // namespace

void advanceMounts(Pose& source, SpringPose& next, const SpringPose* prior, const glm::quat& rotation,
                   float scale, float seconds) {
    const auto& spec = *next.profile;
    const auto n = spec.mounts.size();
    const Vec3 delta = prior ? next.origin - prior->origin : Vec3(0);
    next.mounts.resize(n);
    std::vector<Drive> drives;
    drives.reserve(n);
    for (size_t i = 0; i < n; ++i) {
        const auto& m = spec.mounts[i];
        drives.push_back(prepare(next.mounts[i], prior ? &prior->mounts[i] : nullptr, m, source.matrices.at(m.node),
                                 rotation, scale, delta, seconds));
    }
    const auto h = seconds / float(spec.substeps);
    for (int step = 1; prior && h > 0 && step <= spec.substeps; ++step) {
        for (const auto& pair : spec.couplings) {
            auto& a = next.mounts[pair.a];
            auto& b = next.mounts[pair.b];
            connect(b.shift - a.shift, a.velocity, b.velocity, pair.omega, pair.damping, h);
            connect(b.angle - a.angle, a.spin, b.spin, pair.omega, pair.damping, h);
        }
        for (size_t i = 0; i < n; ++i) {
            const auto& m = spec.mounts[i];
            const auto& d = drives[i];
            auto& s = next.mounts[i];
            const auto frame = glm::slerp(prior->mounts[i].frame, s.frame, float(step) / float(spec.substeps));
            integrate(s.shift, s.velocity, d.linear, frame, m.travel * d.scale, m.omega, m.damping, h);
            integrate(s.angle, s.spin, d.angular, frame, m.angle, m.spinOmega, m.damping, h);
        }
    }

    auto& report = next.report;
    report.mounts = n;
    const auto inverse = glm::conjugate(rotation);
    for (size_t i = 0; i < n; ++i) {
        auto& s = next.mounts[i];
        const float angle = glm::length(s.angle);
        const auto swing = angle > 1.e-7f ? glm::angleAxis(angle, inverse * (s.angle / angle)) : glm::quat(1, 0, 0, 0);
        const auto pivot = inverse * (s.pivot / scale);
        s.correction = glm::mat4_cast(swing);
        s.correction[3] = Vec4(pivot + inverse * (s.shift / scale) - glm::mat3(s.correction) * pivot, 1);
        report.maxShift = std::max(report.maxShift, glm::length(s.shift));
        report.maxAngle = std::max(report.maxAngle, glm::degrees(angle));
        if (prior) {
            const auto& old = prior->mounts[i];
            const float r = spec.mounts[i].radius * drives[i].scale;
            const auto v = glm::distance(s.shift, old.shift), w = glm::distance(s.angle, old.angle);
            const auto speed = std::min(20.f, std::sqrt(v * v + r * r * w * w) / std::max(1.e-8f, seconds));
            report.rmsSpeed += speed * speed;
        }
    }
    applyMounts(next, source);
}

void applyMounts(const SpringPose& state, Pose& pose) {
    for (const auto binding : state.profile->mounted) {
        auto& matrix = pose.matrices.at(binding.node);
        matrix = state.mounts[binding.link].correction * matrix;
    }
}
} // namespace ifscape::animation
