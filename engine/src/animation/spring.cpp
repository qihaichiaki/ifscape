#include "spring_fabric.hpp"
#include "rigid_rig.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <numbers>
#include <stdexcept>

namespace ifscape::animation {
namespace {
using springs::Capsule;
using springs::Particle;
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

// Signed point distance and separating normal in obstacle space. At an edge,
// a particle with non-zero radius should round the corner instead of snapping
// between axis-aligned faces.
struct Obstacle {
    Vec3 center, half;
    float sn, cs;
    bool round;

    float distance(Vec3 q, Vec3& normal) const {
        if (round) {
            const auto l = std::sqrt(q.x * q.x + q.z * q.z);
            const auto side = l - half.x, cap = std::abs(q.y) - half.y;
            const Vec3 radial = l > 1.e-6f ? Vec3(q.x, 0, q.z) / l : Vec3(1, 0, 0);
            const Vec3 up(0, q.y >= 0 ? 1 : -1, 0);
            if (side > 0 && cap > 0) {
                const float d = std::sqrt(side * side + cap * cap);
                normal = (side * radial + cap * up) / d;
                return d;
            }
            normal = side > cap ? radial : up;
            return std::max(side, cap);
        }
        const Vec3 v = q - glm::clamp(q, -half, half);
        const auto d2 = length2(v);
        if (d2 > eps2) {
            const auto d = std::sqrt(d2);
            normal = v / d;
            return d;
        }
        const Vec3 planes = glm::abs(q) - half;
        int i = planes.x >= planes.z ? 0 : 2;
        if (planes.y > planes[i])
            i = 1;
        normal = Vec3(0);
        normal[i] = q[i] >= 0 ? 1 : -1;
        return planes[i];
    }

    float contact(Vec3 p, float radius, Vec3& normal) const {
        const Vec3 d = p - center;
        if (std::abs(d.y) > half.y + radius)
            return 0;
        const Vec3 q(d.x * cs - d.z * sn, d.y, d.x * sn + d.z * cs);
        if (std::abs(q.x) > half.x + radius || std::abs(q.z) > half.z + radius)
            return 0;
        Vec3 n;
        const float depth = radius - distance(q, n);
        normal = {n.x * cs + n.z * sn, n.y, n.z * cs - n.x * sn};
        return depth;
    }
};

Obstacle prepare(const SpringObstacle3D& shape) {
    if (!std::isfinite(length2(shape.center)) || !std::isfinite(shape.yaw) ||
        !glm::all(glm::greaterThan(shape.size, Vec3(0))) || !glm::all(glm::lessThanEqual(shape.size, Vec3(1.e6f))) ||
        (shape.round && shape.size.x != shape.size.z))
        throw std::invalid_argument("spring3D expected a finite obstacle with positive dimensions up to 1e6 m");
    const float yaw = glm::radians(shape.yaw);
    return {shape.center, .5f * shape.size, std::sin(yaw), std::cos(yaw), shape.round};
}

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

// The thickness of an asymmetric pair of sewn grids is the projection
// of the rest gap onto the normal, not the length of the diagonal. Use
// the previous surface for the current substep's unilateral constraints.
struct SurfaceFrame {
    Vec3 rest, live;
};
struct Barrier {
    Vec3 normal;
    float gap, alpha, lambda;
    bool project(Particle& a, Particle& b, float share) {
        const float depth = gap - glm::dot(b.tip - a.tip, normal);
        if (depth <= 0 && lambda == 0)
            return false;
        const float change = std::max(-lambda, (depth - alpha * lambda) / (1 + alpha));
        lambda += change;
        const Vec3 correction = normal * change;
        a.tip -= share * correction;
        b.tip += (1 - share) * correction;
        return lambda > 0;
    }
};
void layers(const SpringProfile& spec, const std::vector<Particle>& points, std::span<SurfaceFrame> frames,
            std::span<Barrier> barriers, float h) {
    for (const auto i : spec.layerNormals) {
        const auto& link = spec.links[i];
        const auto& p = points[i];
        const auto& l = points[link.left.value_or(i)];
        const auto& r = points[link.right.value_or(i)];
        const auto& root = points[link.root];
        const Vec3 rest = glm::cross(r.target - l.target, p.target - root.source);
        const Vec3 live = glm::cross(r.previous - l.previous, p.previous - root.previousSource);
        auto& frame = frames[i];
        frame.rest = length2(rest) > eps2 ? glm::normalize(rest) : Vec3(0);
        const Vec3 smooth = live + .7f * rest;
        frame.live = length2(smooth) > eps2 ? glm::normalize(smooth) : frame.rest;
    }
    const float inv = 1 / std::max(1.e-16f, h * h);
    for (size_t i = 0; i < spec.separations.size(); ++i) {
        const auto& pair = spec.separations[i];
        const Vec3 delta = points[pair.b].target - points[pair.a].target;
        Vec3 normal;
        float gap;
        if (pair.slide && length2(frames[pair.a].rest) > 0) {
            const auto& frame = frames[pair.a];
            gap = glm::dot(delta, frame.rest);
            normal = gap < 0 ? -frame.live : frame.live;
            gap = std::abs(gap);
        } else {
            gap = glm::length(delta);
            normal = gap > 1.e-6f ? delta / gap : Vec3(0);
        }
        barriers[i] = {normal, pair.fraction * gap, pair.compliance * inv, 0};
    }
}

// Each edge accumulates a multiplier over the projection iterations of a
// single substep. Angle-preserving bone lengths remain exact at the end.
struct Seam {
    float length{}, alpha{}, lambda{};
    void project(Particle& a, Particle& b, const SpringProfile::Stitch& s) {
        const Vec3 span = b.tip - (s.anchored ? a.source : a.tip);
        const auto d = glm::length(span);
        if (d < 1.e-6f)
            return;
        const float change = s.stiffness * (d - length - alpha * lambda) / ((s.anchored ? 1 : 2) + alpha);
        lambda += change;
        const Vec3 correction = (change / d) * span;
        if (!s.anchored)
            a.tip += correction;
        b.tip -= correction;
    }
};

// Use the deformed sheet tangent, including open boundaries. The sign of
// the normal cancels in the pressure law. Integrate quadratic normal drag
// analytically so a fast reversal cannot overshoot the local air velocity.
void pressure(const SpringProfile& spec, const SpringPose& state, std::vector<Particle>& particles, float h) {
    for (size_t i = 0; i < particles.size(); ++i) {
        const auto& link = spec.links[i];
        const float coefficient = spec.groups[link.group].pressure;
        if (coefficient == 0)
            continue;
        auto& p = particles[i];
        const Vec3 crosswise = particles[link.right.value_or(i)].previous - particles[link.left.value_or(i)].previous;
        const Vec3 down = link.parent && spec.links[*link.parent].child == link.node
                              ? p.previous - particles[*link.parent].previous : p.target - p.source;
        const Vec3 area = glm::cross(crosswise, down);
        if (length2(area) <= eps2)
            continue;
        const Vec3 normal = glm::normalize(area);
        const float speed = glm::dot(p.air - state.joints[i].velocity, normal);
        const float drag = coefficient * link.response * std::abs(speed) * h;
        p.tip += (h * speed * drag / (1 + drag)) * normal;
    }
}


// Dissipate short waves travelling between neighbours without damping
// a whole panel translating together. Velocities are animation-relative.
void diffuse(const SpringProfile& spec, SpringPose& state, const std::vector<float>& blend) {
    auto pair = [&](size_t i, size_t j) {
        const float amount = blend[spec.links[i].group];
        if (amount == 0)
            return;
        auto& a = state.joints[i].velocity;
        auto& b = state.joints[j].velocity;
        const Vec3 impulse = amount * (b - a);
        a += impulse;
        b -= impulse;
    };
    for (size_t i = 0; i < spec.links.size(); ++i) {
        const auto& link = spec.links[i];
        if (link.parent && spec.links[*link.parent].group == link.group && spec.links[*link.parent].child == link.node)
            pair(i, *link.parent);
        if (link.right)
            pair(i, *link.right);
    }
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
Vec3 direction(Vec3 candidate, Vec3 axis, const SpringProfile::Group& g, float h = 0, float oldW = 1) {
    const auto n = length2(candidate);
    if (n < eps2)
        return axis;
    const Vec3 d = candidate / std::sqrt(n);
    const float cosine = glm::dot(d, axis);
    const bool buffer = h > 0 && g.stopOmega > 0 && cosine < g.stopCos;
    if (!buffer && cosine >= g.limitCos)
        return d;
    const Vec3 tangent = d - axis * cosine;
    const auto t = length2(tangent);
    if (t < eps2)
        return axis;
    if (buffer) {
        // Implicit spring on angular overtravel. Only the part of a step
        // outside the free cone contributes damping. The stop cannot pull
        // a returning joint outwards or damp motion around the rim.
        const float q = std::acos(std::clamp(cosine, -1.f, 1.f)) - g.stopAngle;
        const float old = std::max(0.f, 2 * std::acos(std::min(1.f, std::abs(oldW))) - g.stopAngle);
        const float w = h * g.stopOmega;
        const float c = 2 * g.stopDamping * w;
        const float next = g.stopAngle + std::min(q, (q + c * old) / (1 + c + w * w));
        const float x = std::cos(next);
        if (x >= g.limitCos)
            return x * axis + (std::sin(next) / std::sqrt(t)) * tangent;
    }
    return g.limitCos * axis + (g.limitSin / std::sqrt(t)) * tangent;
}
// Project onto the circle where the obstacle's tangent plane intersects
// the sphere of reachable tips. Pushing along the normal and normalising
// afterwards would leave a strand aimed at the surface buried indefinitely.
Vec3 slide(Vec3 d, Vec3 axis, Vec3 n, float depth) {
    const auto before = glm::dot(d, n);
    const auto after = std::clamp(before + depth, -1.f, 1.f);
    auto tangent = d - before * n;
    if (length2(tangent) < eps2)
        tangent = axis - glm::dot(axis, n) * n;
    if (length2(tangent) < eps2)
        tangent = glm::cross(n, std::abs(n.x) < .8f ? Vec3(1, 0, 0) : Vec3(0, 1, 0));
    return n * after + tangent * std::sqrt((1 - after * after) / length2(tangent));
}

void project(Particle& p, const SpringProfile::Group& group, const std::vector<Capsule>& capsules,
             std::span<const Obstacle> obstacles, float radius, SpringReport3D& report, float h) {
    const auto axis = p.axis;
    auto d = direction(p.tip - p.pivot, axis, group, h, p.swing.w);
    p.tip = p.pivot + p.length * d;
    for (auto index : group.colliders) {
        const auto& c = capsules[index];
        const auto correction = c.contact(p.tip, radius, axis);
        if (correction == Vec3(0))
            continue;
        ++report.contacts;
        p.record(correction, c.travel(p.tip), c.friction);
        d = direction(p.tip + correction - p.pivot, axis, group);
        p.tip = p.pivot + p.length * d;
    }
    for (const auto& obstacle : obstacles) {
        Vec3 normal;
        const float depth = obstacle.contact(p.tip, radius, normal);
        if (depth <= 0)
            continue;
        ++report.obstacles;
        d = direction(slide(d, axis, normal, depth / p.length), axis, group);
        p.tip = p.pivot + p.length * d;
    }
    // The cone excludes antipodes, so shortest-arc transport is continuous.
    p.swing = glm::normalize(glm::quat(1.f + glm::dot(axis, d), glm::cross(axis, d)));
}
} // namespace

struct SpringSlots {
    std::array<std::shared_ptr<const SpringPose>, SpringTick3D::maxSlots> saved;
};

SpringReport3D advanceSprings(const Rig& rig, Mesh& mesh, const Mat4& actor,
                              const std::shared_ptr<const SpringProfile>& profile, const SpringTick3D& tick) {
    if (!(tick.seconds >= 0 && tick.seconds <= .1f && length2(tick.wind) <= 1.e6f))
        throw std::invalid_argument("spring3D expected 0..0.1 seconds and wind within 1000 m/s");
    if (tick.saveSlot > SpringTick3D::maxSlots || tick.loadSlot > SpringTick3D::maxSlots)
        throw std::invalid_argument("spring3D slot outside range");
    if (tick.disabledParts && !profile->rigid)
        throw std::invalid_argument("spring3D disabledParts requires rigidRig");
    if (tick.loadSlot) {
        if (tick.saveSlot || tick.reset || tick.seconds != 0)
            throw std::invalid_argument("spring3D loadSlot requires a separate zero-second sample");
        const auto& slots = mesh.springSlots;
        if (!slots || !slots->saved[tick.loadSlot - 1] || slots->saved[tick.loadSlot - 1]->profile != profile)
            throw std::invalid_argument("spring3D missing slot for this actor and profile");
        mesh.springs = slots->saved[tick.loadSlot - 1];
        return Spring3D::inspect(mesh);
    }
    const auto publish = [&](std::shared_ptr<const SpringPose> pose, bool invalidate) {
        if (tick.saveSlot) {
            if (!pose || pose->profile != profile)
                throw std::invalid_argument("spring3D saveSlot needs a sampled pose");
            // Copy the small index only. World snapshots and other actors
            // keep their own immutable bookmarks on divergent timelines.
            auto slots = !invalidate && mesh.springSlots ? std::make_shared<SpringSlots>(*mesh.springSlots)
                                                         : std::make_shared<SpringSlots>();
            slots->saved[tick.saveSlot - 1] = pose;
            mesh.springSlots = std::move(slots);
        } else if (invalidate)
            mesh.springSlots.reset();
        mesh.springs = std::move(pose);
    };
    std::array<Obstacle, SpringTick3D::maxObstacles> storage;
    if (tick.obstacles.size() > storage.size())
        throw std::invalid_argument("spring3D expected at most 8 obstacles");
    std::span<Obstacle> obstacles(storage.data(), tick.obstacles.size());
    std::transform(tick.obstacles.begin(), tick.obstacles.end(), obstacles.begin(), prepare);
    if (!tick.reset && (tick.seconds == 0 ||
        ((profile->soft || profile->rigid) && tick.seconds <= 1.e-6f && mesh.springs && mesh.springs->profile == profile))) {
        if (tick.saveSlot)
            publish(mesh.springs, false);
        return Spring3D::inspect(mesh);
    }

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
    const bool tracking = profile->rigid && !profile->rigid->drives.empty();
    rig.evaluate(mesh, false, source, work, tracking ? PoseOutput::SpringBase : PoseOutput::SpringSource);
    const auto point = [&](size_t node, Vec3 local = Vec3(0)) {
        const Vec3 p = axes * Vec3(source.matrices.at(node) * Vec4(local, 1));
        if (!(length2(p) < 1.e12f))
            throw std::invalid_argument("spring3D expected a finite joint position");
        return p;
    };
    const auto& spec = *profile;
    const size_t n = spec.links.size();
    const SpringPose* prior = mesh.springs.get();
    // Reset the entire pressure and simulation history on a real scale
    // change. A yaw-only transform can change column length by a few ulps.
    if (spec.rigid && prior && prior->rigid && std::abs(prior->rigid->scale - scale) > scale * 1.e-5f)
        prior = nullptr;
    if (prior && (prior->profile != profile || tick.reset || (spec.soft && !prior->soft) ||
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
    if (spec.rigid) {
        advanceRigidRig(rig, source, *next, prior, rotation, scale, tick);
        publish(std::move(next), !prior);
        return report;
    }
    // Feed the displaced bones to both animated capsules and cloth roots.
    if (!spec.mounts.empty())
        advanceMounts(source, *next, prior, rotation, scale, tick.seconds);
    if (spec.soft || !spec.reactions.empty())
        next->toModel = glm::transpose(unit) / scale;
    if (!spec.reactions.empty()) {
        springs::react(*next, source, prior, tick.seconds);
    }

    std::vector<Particle> particles(n);
    next->skin.reserve(spec.samples.influences.size());
    for (const auto& binding : spec.samples.influences)
        next->skin.push_back(point(binding.node, binding.offset));
    std::vector<Vec3> skin(next->skin.size());
    std::vector<float> impulses(spec.samples.contacts.size());
    std::vector<Capsule> colliders(spec.capsules.size());
    next->colliders.reserve(colliders.size());
    for (const auto& c : spec.capsules)
        next->colliders.push_back({point(c.first, c.a), point(c.last, c.b),
                                   c.inside ? point(*c.inside, c.insideOffset) : Vec3(0)});
    for (size_t i = 0; i < n; ++i) {
        const auto& link = spec.links[i];
        const auto& g = spec.groups[link.group];
        auto& joint = next->joints[i];
        joint.pivot = point(link.node);
        joint.target = link.child ? point(*link.child) : point(link.node, link.tip);
        if (length2(joint.target - joint.pivot) <= eps2)
            throw std::invalid_argument("spring3D zero-length segment at #" + std::to_string(link.node));
        if (g.soft)
            continue;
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
        particles[i].swing = prior ? prior->joints[i].swing : glm::quat(1, 0, 0, 0);
        particles[i].air = air;
    }
#ifdef _WIN32
    if (spec.soft && tick.seconds > 1.e-6f) {
        springs::Scenery collide;
        if (!obstacles.empty()) {
            for (auto& obstacle : obstacles)
                obstacle.center -= origin;
            collide = [&](Vec3 p, float radius) {
                for (const auto& obstacle : obstacles) {
                    Vec3 normal;
                    const float depth = obstacle.contact(p, radius, normal);
                    if (depth > 0)
                        p += normal * depth;
                }
                return p;
            };
        }
        springs::advanceFabric(source, *next, prior, tick, axes, scale, particles, collide);
    }
#endif
    const auto fabricContacts = report.separations, fabricObstacles = report.obstacles;
    const auto fabricSkin = report.skinContacts;
    const auto surfaceMask = (spec.soft ? 0 : spec.surfaceMask) | spec.samples.mask;
    const float h = tick.seconds / float(spec.substeps);
    std::vector<Seam> seams(spec.stitches.size());
    std::vector<Barrier> barriers(spec.separations.size());
    std::vector<SurfaceFrame> frames(spec.layerNormals.empty() ? 0 : n);
    std::vector<springs::Push> pushes(spec.soft || spec.panels.empty() ? 0 : n);
    springs::ContactGrid grid;
    std::vector<springs::Load> loads(spec.supported.empty() ? 0 : n);
    std::vector<float> diffusion;
    diffusion.reserve(spec.groups.size());
    for (const auto& g : spec.groups)
        diffusion.push_back(.5f * (1 - std::exp(-g.viscosity * h)));
    springs::prepareContacts(colliders, *next, prior, scale, h, spec.iterations);
    for (int step = 1; h > 0 && step <= spec.substeps; ++step) {
        const auto t = float(step) / float(spec.substeps);
        // The particles use actor-relative coordinates. Keep scenery still
        // even as the actor accelerates, turns or rides a platform.
        for (size_t i = 0; i < obstacles.size(); ++i)
            obstacles[i].center = (tick.obstacles[i].center - origin) + (1 - t) * delta;
        springs::sampleContacts(colliders, *next, prior, t, 1.f / float(spec.substeps));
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
            if (g.soft) {
                p.tip = p.target + glm::mix(old.offset, joint.offset, t);
                p.previous = p.tip - ((joint.target + joint.offset) - (old.target + old.offset)) /
                                        float(spec.substeps);
                p.previousSource = p.source - (joint.pivot - old.pivot) / float(spec.substeps);
                continue;
            }
            const float k = g.omega * g.omega;
            const Vec3 velocity = (joint.velocity + h * (p.acceleration - k * joint.offset)) /
                                  (1 + h * (2 * g.damping * g.omega + g.drag + h * k));
            p.previous = p.target + joint.offset - (joint.target - old.target) / float(spec.substeps);
            p.previousSource = p.source - (joint.pivot - old.pivot) / float(spec.substeps);
            p.tip = p.target + joint.offset + h * velocity;
            p.push = p.motion = Vec3(0);
            p.influence = p.friction = 0;
        }
        for (size_t i = 0; i < spec.stitches.size(); ++i) {
            const auto& s = spec.stitches[i];
            const auto& a = particles[s.a];
            seams[i] = {glm::distance(s.anchored ? a.source : a.target, particles[s.b].target),
                        s.compliance / std::max(1.e-16f, h * h), 0};
        }
        layers(spec, particles, frames, barriers, h);
        std::fill(impulses.begin(), impulses.end(), 0);
        for (size_t i = 0; i < skin.size(); ++i)
            skin[i] = prior ? glm::mix(prior->skin[i], next->skin[i], t) : next->skin[i];
        pressure(spec, *next, particles, h);
        if (surfaceMask)
            grid.build(colliders, surfaceMask);
        if (spec.lead > 0 && !spec.soft)
            springs::anticipate(spec, particles, colliders, scale, h);
        if (!loads.empty())
            springs::support(spec, particles, colliders, loads, scale);
        if (prior && spec.sweepMask)
            springs::sweep(spec, particles, colliders, scale, h, report);

        for (int iteration = 0; iteration < spec.iterations; ++iteration) {
            report.contacts = 0;
            report.separations = fabricContacts;
            report.obstacles = fabricObstacles;
            for (size_t i = 0; i < spec.stitches.size(); ++i) {
                const auto& s = spec.stitches[i];
                seams[i].project(particles[s.a], particles[s.b], s);
            }
            springs::edges(spec, particles, colliders, scale, report);
            if (!pushes.empty())
                springs::surfaces(spec, particles, colliders, grid, pushes, scale, report);
            for (size_t i = 0; i < spec.separations.size(); ++i) {
                const auto& pair = spec.separations[i];
                report.separations += barriers[i].project(particles[pair.a], particles[pair.b], pair.share);
            }
            // Distribute contact-induced curvature before closing the links.
            for (size_t i = 0; i < n; ++i) {
                const auto& link = spec.links[i];
                const float strength = link.bend;
                if (spec.groups[link.group].soft)
                    continue;
                if (i == link.root && spec.groups[link.group].fabric) {
                    auto& p = particles[i];
                    p.tip += strength * (p.target - p.tip);
                    continue;
                }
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
            if (!skin.empty())
                report.skinContacts = fabricSkin + springs::skinContacts(spec, spec.samples, particles, skin,
                                                                         impulses, h, grid, colliders, scale);
            // Parent first, exact bone length at every pass. A descendant
            // separated by static helper nodes inherits its parent's swing.
            for (size_t i = 0; i < n; ++i) {
                const auto& link = spec.links[i];
                const auto& g = spec.groups[link.group];
                auto& p = particles[i];
                p.pivot = p.source;
                if (g.soft) {
                    if (link.parent)
                        p.pivot = particles[*link.parent].tip;
                    const Vec3 span = p.tip - p.pivot;
                    const auto d = length2(span) > eps2 ? glm::normalize(span) : p.axis;
                    const auto cosine = glm::dot(p.axis, d);
                    p.swing = cosine > -.99999f
                        ? glm::normalize(glm::quat(1.f + cosine, glm::cross(p.axis, d)))
                        : glm::quat(1, 0, 0, 0);
                    continue;
                }
                if (link.parent) {
                    const auto& parent = particles[*link.parent];
                    p.pivot = parent.pivot + parent.swing * (p.source - parent.source);
                }
                // Elastic resistance acts once per substep. Further contact
                // iterations still enforce the absolute anatomical limit.
                project(p, g, colliders, obstacles, link.radius * scale, report, iteration == 0 ? h : 0);
            }
        }
        for (size_t i = 0; i < n; ++i) {
            auto& joint = next->joints[i];
            const auto& p = particles[i];
            const Vec3 offset = p.tip - p.target;
            const bool soft = spec.groups[spec.links[i].group].soft;
            // A new or teleported actor may start inside several of its
            // colliders. Let the garment settle onto the body without
            // launching the tips at the depenetration speed.
            if (!soft) {
                joint.velocity = prior ? rate(offset - joint.offset - p.recovery(), h, 20) : Vec3(0);
                joint.offset = offset;
            }
            if (step == spec.substeps) {
                joint.swing = glm::normalize(glm::conjugate(rotation) * p.swing * rotation);
                report.maxOffset = std::max(report.maxOffset, glm::length(offset));
                if (prior)
                    report.rmsSpeed += length2(rate(offset - prior->joints[i].offset, tick.seconds, 20));
            }
        }
        diffuse(spec, *next, diffusion);
    }
    report.rmsSpeed = std::sqrt(report.rmsSpeed / float(n + report.mounts));
    publish(std::move(next), !prior);
    return report;
}

void applySprings(const Mesh& mesh, Pose& pose) {
    const auto& state = *mesh.springs;
    const auto& spec = *state.profile;
    if (spec.model != mesh.model)
        return;
    if (state.rigid) {
        for (size_t i : spec.rigid->order) {
            pose.matrices.at(i) = state.rigid->correction.at(i) * pose.matrices[i];
            if (!state.rigid->shifts.empty())
                pose.matrices[i][3] += Vec4(state.rigid->shifts[i], 0);
        }
        return;
    }
    applyMounts(state, pose);
    springs::applyReactions(state, pose);
    // Build one rigid correction per driver. Descendants without their own
    // driver reuse the nearest correction. No second traversal per chain.
    std::vector<Mat4> motion(spec.links.size());
    for (size_t i = 0; i < spec.links.size(); ++i) {
        const auto& link = spec.links[i];
        const auto pivot = pose.matrices.at(link.node)[3];
        Vec3 moved(link.parent ? motion[*link.parent] * pivot : pivot);
        if (link.parent && spec.groups[link.group].soft)
            moved = Vec3(pivot) + state.toModel * state.joints[*link.parent].offset;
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
