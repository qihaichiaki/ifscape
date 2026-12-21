#include "spring.hpp"
#include <algorithm>
#include <cmath>
#include <numbers>
#include <stdexcept>

namespace ifscape::animation {
namespace {
constexpr float eps2 = 1.e-12f;
float length2(Vec3 d) { return glm::dot(d, d); }
Vec3 capped(Vec3 v, float speed) {
    const auto n = length2(v);
    if (!std::isfinite(n))
        throw std::invalid_argument("spring3D non-finite velocity");
    return n > speed * speed ? v * (speed / std::sqrt(n)) : v;
}
Vec3 rate(Vec3 displacement, float seconds, float limit) {
    // Tiny nonzero steps are valid. Avoid overflow in finite differences
    // without changing the integration time or advancing a paused actor.
    return capped(displacement / std::max(1.e-8f, seconds), limit);
}
struct Particle {
    Vec3 source, target;          // interpolated animated segment
    Vec3 pivot, tip, acceleration, axis;
    float length;
    glm::quat swing;              // absolute swing from authored world orientation
};
struct Capsule {
    Vec3 a, ab;
    float inv, radius, stiffness;
};

// Two overlapping travelling waves approximate the unsteady part of the
// airflow over a garment. Use one continuous field for neighbouring panels.
// Both lateral and vertical components vanish with horizontal relative air.
Vec3 flutter(Vec3 air, Vec3 p, float phase) {
    const float a = 7.5f * p.x + 5.f * p.y - 3.f * p.z + 109.f * phase;
    const float b = -13.f * p.x + 11.f * p.y + 8.f * p.z + 197.f * phase;
    const float side = .68f * std::sin(a) + .32f * std::sin(b);
    const float up = .52f * std::cos(a) - .24f * std::cos(b);
    return Vec3(air.z * side, std::sqrt(air.x * air.x + air.z * air.z) * up, -air.x * side);
}

// Keep a fraction of the animated gap along the animated separation axis.
// An unsigned distance constraint would preserve an already inverted layer.
bool separate(Particle& a, Particle& b, float fraction) {
    const Vec3 gap = b.target - a.target;
    const float n = length2(gap);
    const float shortfall = fraction * n - glm::dot(b.tip - a.tip, gap);
    if (shortfall <= 0 || n < eps2)
        return false;
    const auto correction = gap * (.5f * shortfall / n);
    a.tip -= correction;
    b.tip += correction;
    return true;
}

// Preserve the animated curvature. Interpolate displacement at the middle
// joint using segment lengths, and share the correction among ALL movable
// endpoints. A one-way correction from parent to child amplifies each tiny
// swing down a long chain until the tail oscillates even under steady wind.
void bend(Particle* a, Particle& b, Particle& c, float stiffness) {
    const float t = b.length / (b.length + c.length);
    const float s = a ? 1 - t : 0;
    Vec3 residual = (b.tip - b.target) - t * (c.tip - c.target);
    if (a)
        residual -= s * (a->tip - a->target);
    const Vec3 correction = residual * (stiffness / (1 + s * s + t * t));
    if (a)
        a->tip += s * correction;
    b.tip -= correction;
    c.tip += t * correction;
}

// A cone in animated space, not relative to gravity. It remains meaningful
// when an authored curl points up, or a skirt is already raised by a knee.
Vec3 direction(Vec3 candidate, Vec3 axis, const SpringProfile::Group& g) {
    const auto n = length2(candidate);
    if (n < eps2)
        return axis;
    const Vec3 d = candidate / std::sqrt(n);
    const float cosine = glm::dot(d, axis);
    if (cosine >= g.limitCos)
        return d;
    const Vec3 tangent = d - axis * cosine;
    const auto t = length2(tangent);
    return t < eps2 ? axis : g.limitCos * axis + (g.limitSin / std::sqrt(t)) * tangent;
}
void project(Particle& p, const SpringProfile::Group& group, const std::vector<Capsule>& capsules,
             float radius, size_t& contacts) {
    const auto axis = p.axis;
    auto d = direction(p.tip - p.pivot, axis, group);
    p.tip = p.pivot + p.length * d;
    for (auto index : group.colliders) {
        const auto& c = capsules[index];
        const Vec3 nearest = c.a + c.ab * std::clamp(glm::dot(c.ab, p.tip - c.a) * c.inv, 0.f, 1.f);
        const Vec3 separation = p.tip - nearest;
        const float r = c.radius + radius, distance2 = length2(separation);
        if (distance2 >= r * r)
            continue;
        ++contacts;
        const Vec3 normal = distance2 > eps2 ? separation / std::sqrt(distance2) : axis;
        d = direction(glm::mix(p.tip, nearest + r * normal, c.stiffness) - p.pivot, axis, group);
        p.tip = p.pivot + p.length * d;
    }
    // The cone excludes antipodes, so shortest-arc transport is continuous.
    p.swing = glm::normalize(glm::quat(1.f + glm::dot(axis, d), glm::cross(axis, d)));
}
} // namespace

SpringReport3D advanceSprings(const Rig& rig, Mesh& mesh, const Mat4& actor,
                              const std::shared_ptr<const SpringProfile>& profile, const SpringTick3D& tick) {
    if (!(tick.seconds >= 0 && tick.seconds <= .1f && length2(tick.wind) <= 1.e6f))
        throw std::invalid_argument("spring3D expected 0..0.1 seconds and wind within 1000 m/s");
    if (tick.seconds == 0 && !tick.reset)
        return Spring3D::inspect(mesh);

    const Vec3 origin(actor[3]);
    const glm::mat3 axes(actor);
    const auto scale = glm::length(axes[0]);
    if (!(scale > 1.e-6f && scale < 1.e6f && std::isfinite(length2(origin))))
        throw std::invalid_argument("spring3D expected a finite actor transform");
    const auto unit = axes / scale;
    const auto rotation = glm::normalize(glm::quat_cast(unit));
    const auto orthogonal = glm::mat3_cast(rotation);
    for (int i = 0; i < 3; ++i)
        if (!(length2(orthogonal[i] - unit[i]) < 1.e-6f))
            throw std::invalid_argument("spring3D actors require uniform scale and no shear or reflection");

    Pose source;
    PoseWorkspace work;
    rig.evaluate(mesh, false, source, work, PoseOutput::SpringSource);
    const auto point = [&](size_t node, Vec3 local = Vec3(0)) {
        const Vec3 p = axes * Vec3(source.matrices.at(node) * Vec4(local, 1));
        if (!(length2(p) < 1.e12f))
            throw std::invalid_argument("spring3D expected a finite joint position");
        return p;
    };
    const auto& spec = *profile;
    const size_t n = spec.links.size();
    const SpringPose* prior = mesh.springs.get();
    if (prior && (prior->profile != profile || tick.reset ||
                  length2(origin - prior->origin) > spec.teleport * spec.teleport))
        prior = nullptr;
    const Vec3 delta = prior ? origin - prior->origin : Vec3(0);
    auto next = std::make_shared<SpringPose>();
    next->origin = origin;
    next->time = (prior ? prior->time : 0.) + tick.seconds;
    const auto phase = float(std::fmod(next->time, 100.) * (2 * std::numbers::pi / 100.));
    next->profile = profile;
    next->joints.resize(n);
    auto& report = next->report;
    report.joints = n;
    report.reset = !prior;

    std::vector<Particle> particles(n);
    std::vector<Capsule> colliders(spec.capsules.size());
    next->colliders.reserve(colliders.size());
    for (const auto& c : spec.capsules)
        next->colliders.push_back({point(c.first, c.a), point(c.last, c.b)});
    for (size_t i = 0; i < n; ++i) {
        const auto& link = spec.links[i];
        const auto& g = spec.groups[link.group];
        auto& joint = next->joints[i];
        joint.pivot = point(link.node);
        joint.target = link.child ? point(*link.child) : point(link.node, link.tip);
        if (length2(joint.target - joint.pivot) <= eps2)
            throw std::invalid_argument("spring3D zero-length segment at #" + std::to_string(link.node));
        if (prior) {
            const auto& old = prior->joints[i];
            joint.targetVelocity = rate(joint.target - old.target + delta, tick.seconds, 40);
            // Character controllers and foot locks can change velocity in
            // one tick. Filter the drive only; never lag collision geometry.
            if (g.velocityHalfLife > 0)
                joint.targetVelocity = glm::mix(joint.targetVelocity, old.targetVelocity,
                                                std::exp2(-tick.seconds / g.velocityHalfLife));
            joint.velocity = capped(old.velocity - g.inertia * link.response *
                                    (joint.targetVelocity - old.targetVelocity), 20);
            joint.offset = old.offset;
        }
        // A clamped strand has almost no travel at its root. Tapering the
        // forcing avoids a sharp hinge at the first segment of a long skirt.
        Vec3 air = tick.wind * g.wind - joint.targetVelocity;
        if (g.flutter > 0)
            air += g.flutter * flutter(air, joint.target, phase);
        particles[i].acceleration = link.response * (Vec3(0, -9.81f * g.gravity, 0) + g.drag * air);
    }
    const float h = tick.seconds / float(spec.substeps);
    for (size_t i = 0; i < colliders.size(); ++i) {
        const auto& shape = spec.capsules[i];
        colliders[i].radius = shape.radius * scale;
        // Give soft contacts (e.g. fingertips brushing hair) a short
        // response time. Distribute closure across all solver iterations.
        colliders[i].stiffness = shape.contactHalfLife > 0
            ? 1 - std::exp2(-h / (shape.contactHalfLife * float(spec.iterations))) : 1;
    }
    for (int step = 1; h > 0 && step <= spec.substeps; ++step) {
        const auto t = float(step) / float(spec.substeps);
        for (size_t i = 0; i < colliders.size(); ++i) {
            const auto& end = next->colliders[i];
            const auto& begin = prior ? prior->colliders[i] : end;
            auto& c = colliders[i];
            c.a = glm::mix(begin.a, end.a, t);
            c.ab = glm::mix(begin.b, end.b, t) - c.a;
            c.inv = 1 / std::max(length2(c.ab), eps2);
        }
        for (size_t i = 0; i < n; ++i) {
            const auto& g = spec.groups[spec.links[i].group];
            const auto& joint = next->joints[i];
            const auto& old = prior ? prior->joints[i] : joint;
            auto& p = particles[i];
            p.source = glm::mix(old.pivot, joint.pivot, t);
            p.target = glm::mix(old.target, joint.target, t);
            // An animation cut can reverse a bone in one tick. Its midpoint
            // may vanish, in which case prefer the current axis.
            if (length2(p.target - p.source) <= eps2)
                p.target = p.source + (joint.target - joint.pivot);
            p.length = glm::length(p.target - p.source);
            if (!(p.length > 1.e-6f && p.length < 1.e6f))
                throw std::invalid_argument("spring3D cannot orient a collapsed bone");
            p.axis = (p.target - p.source) / p.length;
            const float k = g.omega * g.omega;
            const Vec3 velocity = (joint.velocity + h * (p.acceleration - k * joint.offset)) /
                                  (1 + h * (2 * g.damping * g.omega + g.drag + h * k));
            p.tip = p.target + joint.offset + h * velocity;
        }

        // One bending pass per substep. Do not couple a dangling accessory
        // to an unrelated segment or a driver on a different branch.
        for (size_t i = 0; i < n; ++i) {
            const auto& link = spec.links[i];
            const float strength = spec.groups[link.group].bend;
            if (strength == 0 || !link.parent)
                continue;
            const auto& parent = spec.links[*link.parent];
            if (parent.group != link.group || parent.child != link.node)
                continue;
            Particle* a = nullptr;
            if (parent.parent && spec.links[*parent.parent].child == parent.node &&
                spec.links[*parent.parent].group == link.group)
                a = &particles[*parent.parent];
            bend(a, particles[*link.parent], particles[i], strength);
        }

        size_t contacts = 0;
        for (int iteration = 0; iteration < spec.iterations; ++iteration) {
            contacts = 0;
            report.separations = 0;
            for (const auto& stitch : spec.stitches) {
                auto& a = particles[stitch.a];
                auto& b = particles[stitch.b];
                const Vec3 span = b.tip - a.tip;
                const auto d = glm::length(span);
                if (d < 1.e-6f)
                    continue;
                const Vec3 correction = .5f * stitch.stiffness * (1 - glm::length(b.target - a.target) / d) * span;
                a.tip += correction;
                b.tip -= correction;
            }
            for (const auto& pair : spec.separations)
                report.separations += separate(particles[pair.a], particles[pair.b], pair.fraction);
            // Parent first, exact bone length at every pass. A descendant
            // separated by static helper nodes inherits its parent's swing.
            for (size_t i = 0; i < n; ++i) {
                const auto& link = spec.links[i];
                const auto& g = spec.groups[link.group];
                auto& p = particles[i];
                p.pivot = p.source;
                if (link.parent) {
                    const auto& parent = particles[*link.parent];
                    p.pivot = parent.pivot + parent.swing * (p.source - parent.source);
                }
                project(p, g, colliders, link.radius * scale, contacts);
            }
        }
        report.contacts = contacts;
        for (size_t i = 0; i < n; ++i) {
            auto& joint = next->joints[i];
            const auto& p = particles[i];
            const Vec3 offset = p.tip - p.target;
            // A new or teleported actor may start inside several of its
            // colliders. Let the garment settle onto the body without
            // launching the tips at the depenetration speed.
            joint.velocity = prior ? rate(offset - joint.offset, h, 20) : Vec3(0);
            joint.offset = offset;
            if (step == spec.substeps) {
                joint.swing = glm::normalize(glm::conjugate(rotation) * p.swing * rotation);
                report.maxOffset = std::max(report.maxOffset, glm::length(offset));
                if (prior)
                    report.rmsSpeed += length2(rate(offset - prior->joints[i].offset, tick.seconds, 20));
            }
        }
    }
    report.rmsSpeed = std::sqrt(report.rmsSpeed / float(n));
    mesh.springs = std::move(next);
    return report;
}

void applySprings(const Mesh& mesh, Pose& pose) {
    const auto& state = *mesh.springs;
    const auto& spec = *state.profile;
    if (spec.model != mesh.model)
        return;
    // Build one rigid correction per driver. Descendants without their own
    // driver reuse the nearest correction. No second traversal per chain.
    std::vector<Mat4> motion(spec.links.size());
    for (size_t i = 0; i < spec.links.size(); ++i) {
        const auto& link = spec.links[i];
        const auto pivot = pose.matrices.at(link.node)[3];
        const Vec3 moved(link.parent ? motion[*link.parent] * pivot : pivot);
        auto& m = motion[i];
        m = glm::mat4_cast(state.joints[i].swing);
        m[3] = Vec4(moved - glm::mat3(m) * Vec3(pivot), 1);
    }
    for (const auto binding : spec.bindings) {
        auto& m = pose.matrices.at(binding.node);
        m = motion[binding.link] * m;
    }
}
} // namespace ifscape::animation
