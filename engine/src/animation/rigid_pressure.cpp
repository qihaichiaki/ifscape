#include "rigid_drive.hpp"
#include "rigid_grant.hpp"
#include "physics/skin_shape.hpp"

namespace ifscape::animation {
namespace {
using articulation::MotionSample;
using springs::Capsule;

float length2(Vec3 v) {
    return glm::dot(v, v);
}

float distance2(Vec3 p, Vec3 a, Vec3 edge) {
    const auto u = std::clamp(glm::dot(p - a, edge) / std::max(1.e-12f, length2(edge)), 0.f, 1.f);
    return length2(p - a - edge * u);
}

// A skin point has no independent mass. Evaluate it on the moving rigid
// bodies on each solver step. Only the selected carriers can receive an
// impulse. Unless finite joint inertias are supplied the boundary is kinematic.
class SkinPressure final : public articulation::Surface {
    struct Weight {
        int body, motor, grant;
        float value;
        bool free;
        Vec3 start, change;
    };
    struct Particle {
        size_t first, count;
        uint64_t mask;
        float radius;
    };
    struct Load {
        Vec3 point{0}, separation{0}, velocity{0};
        float weight{}, friction{}, share{};
    };
    using Range = SpringProfile::Support::Point;
    struct Patch {
        const articulation::SkinShape* shape{};
        std::vector<Range> vertices, samples, outer;
        float outerRadius{};
        bool continuous{};
        std::vector<Vec3> positions, moves, probes, deltas;
        std::vector<articulation::SkinShape::Hit> hits;
        std::vector<articulation::SkinShape::Bounds> bounds;
        float radius{}, thickness{}, friction{}, stiffness{}, dissipation{};
        std::optional<Vec3> inside;
        bool reverse{};
        Vec3 motion{0};
    };
    struct Inheritance {
        int body;
        float shift, turn;
        Vec3 arm, first, last;
        articulation::Frame start, end;
        std::optional<GrantTransform> current, next;

        void sample(const articulation::Frame& solved, float t, float fraction) {
            const auto at = [&](float time) {
                return articulation::Frame{glm::mix(start.center, end.center, time),
                                           glm::slerp(start.rotation, end.rotation, time)};
            };
            current.emplace(solved, at(t), arm, glm::mix(first, last, t), shift, turn);
            // Hold the body still while differencing the animated part.
            next.emplace(solved, at(t + fraction), arm, glm::mix(first, last, t + fraction), shift, turn);
        }
    };
    std::vector<Inheritance> grants;
    std::vector<Patch> patches;
    std::vector<Weight> weights;
    std::vector<Particle> particles;
    std::vector<Load> loads;
    std::vector<Capsule> volumes;
    std::span<const SpringPose::Segment> starts, ends;
    uint64_t mask{}, sweep{};
    std::optional<SkinDrives> drives;

  public:
    SkinPressure(const Pose& source, SpringPose& next, RigidPose& pose, const SpringPose* prior, glm::quat rotation) {
        const auto& profile = *next.profile;
        const auto& rig = *profile.rigid;
        frequency = rig.pressureHz;
        if (!rig.drives.empty()) {
            drives.emplace(source, profile, pose, prior ? prior->rigid.get() : nullptr, rotation);
            boundary = &*drives;
        }
        const float scale = 1 / rig.unit;
        const auto point = [&](size_t i, Vec3 offset) {
            return rotation * Vec3(source.matrices[i] * Vec4(offset, 1)) * scale;
        };
        for (const auto& g : rig.grants) {
            const int body = rig.driver[g.source];
            const auto& offset = rig.bindings[body].offset;
            const auto pivot = point(g.node, Vec3(0));
            const auto& target = pose.history.targets[body];
            const auto* before = prior ? prior->rigid.get() : nullptr;
            const auto first = before ? before->grantPivots.at(grants.size()) : pivot;
            const auto start = before ? before->history.targets[body] : target;
            grants.push_back({body,
                              g.shift,
                              g.turn,
                              glm::conjugate(offset.rotation) * -offset.center,
                              first,
                              pivot,
                              start,
                              target,
                              {},
                              {}});
            pose.grantPivots.push_back(pivot);
        }
        volumes.resize(profile.capsules.size());
        next.animated.reserve(volumes.size());
        for (size_t i = 0; i < volumes.size(); ++i) {
            const auto& c = profile.capsules[i];
            next.animated.push_back(
                {point(c.first, c.a), point(c.last, c.b), c.inside ? point(*c.inside, c.insideOffset) : Vec3(0)});
            auto& volume = volumes[i];
            volume.radius = c.radius * scale;
            volume.friction = c.friction;
            volume.wrap = c.wrap * scale;
            volume.guided = false; // Grid bounds use only true radii, including on the back.
            if (frequency > 0 && c.inside) {
                mask |= uint64_t(1) << i;
                if (c.continuous)
                    sweep |= uint64_t(1) << i;
            }
        }
        ends = next.animated;
        starts = prior ? prior->animated : ends;
        loads.resize(rig.bindings.size());
        // Cache contact levers in body space. Interpolate changing weights'
        // offsets (e.g. keyed descendants) and animated boundary samples.
        const auto& samples = profile.samples;
        const auto disabled = pose.history.disabledParts;
        const auto previous = prior ? prior->rigid->history.disabledParts : disabled;
        // Address history by the immutable source indices. Filtering one
        // patch must never splice its last-frame sweep into another patch.
        weights.reserve(samples.influences.size());
        pose.surfaceOffsets.resize(samples.influences.size());
        pose.inside.resize(samples.supports.size());
        patches.reserve(samples.supports.size());
        const auto cache = [&](const auto& c, bool wasActive) {
            const Range range{weights.size(), c.count, {}};
            for (size_t j = c.first; j < c.first + c.count; ++j) {
                const auto& w = samples.influences[j];
                const int d = rig.driver[w.link.value_or(w.node)];
                const bool dynamic = d >= 0 && rig.bindings[d].mode == 1;
                const bool attached = dynamic && rig.bindings[d].filter.active(disabled);
                auto offset = point(w.node, w.offset);
                if (attached) {
                    const auto& f = pose.history.targets[d];
                    offset = glm::conjugate(f.rotation) * (offset - f.center);
                }
                const bool sameFrame = !dynamic || attached == rig.bindings[d].filter.active(previous);
                const auto from = prior && wasActive && sameFrame ? prior->rigid->surfaceOffsets[j] : offset;
                auto grant = rig.pressureGrant[w.node];
                if (grant >= 0 && !rig.bindings[grants[grant].body].filter.active(disabled))
                    grant = -1;
                const auto body = grant >= 0 ? grants[grant].body : (attached ? d : -1);
                const int motor = drives && body < 0 ? rig.driveOf[w.node] : -1;
                weights.push_back({body, motor, grant, w.weight, attached && w.link.has_value(), from, offset - from});
                pose.surfaceOffsets[j] = offset;
            }
            return range;
        };
        for (const auto& c : samples.contacts) {
            if (!c.mask)
                break;
            if (!(c.mask & mask) || !c.filter.active(disabled))
                continue;
            particles.push_back({weights.size(), c.count, c.mask & mask, c.radius * scale});
            cache(c, c.filter.active(previous));
        }
        if (frequency > 0)
            for (size_t i = 0; i < samples.supports.size(); ++i) {
                const auto& c = samples.supports[i];
                if (!c.filter.active(disabled))
                    continue;
                const bool wasActive = c.filter.active(previous);
                auto& p = patches.emplace_back();
                p.shape = c.shape.get();
                p.radius = c.radius * scale;
                p.thickness = c.thickness * scale;
                p.continuous = c.continuous;
                p.friction = c.friction;
                p.stiffness = c.stiffness;
                p.dissipation = c.dissipation;
                if (c.inside) {
                    const auto current = point(*c.inside, c.insideOffset);
                    p.inside = prior && wasActive ? prior->rigid->inside[i] : current;
                    p.motion = current - *p.inside;
                    p.reverse = c.reverse;
                    pose.inside[i] = current;
                }
                p.vertices.reserve(c.vertices.size());
                p.samples.reserve(c.samples.size());
                for (const auto& vertex : c.vertices)
                    p.vertices.push_back(cache(vertex, wasActive));
                for (const auto& probe : c.samples)
                    if (probe.filter.active(disabled))
                        p.samples.push_back(cache(probe, wasActive && probe.filter.active(previous)));
                if (c.sweepOuter) {
                    p.outerRadius = c.outerRadius * scale;
                    p.outer.reserve(c.outerFit.size());
                    for (const auto& v : c.outerFit)
                        if (v.filter.active(disabled))
                            p.outer.push_back(cache(v, wasActive && v.filter.active(previous)));
                }
                p.positions.resize(p.vertices.size());
                p.moves.resize(p.vertices.size());
                p.probes.resize(p.samples.size());
                p.deltas.resize(p.samples.size());
            }
    }

    // One representative contact per primary carrier and patch. This
    // keeps a change in sampling density from multiplying the load.
    void pairContacts(Patch& patch, const auto& evaluate, float h, float t, std::span<const MotionSample> state) {
        for (size_t i = 0; i < patch.vertices.size(); ++i)
            std::tie(patch.positions[i], patch.moves[i]) = evaluate(patch.vertices[i]);
        patch.shape->refit(patch.positions, patch.bounds,
                           patch.outer.empty() && !patch.continuous ? std::span<const Vec3>{}
                                                                    : std::span<const Vec3>(patch.moves));

        for (size_t i = 0; i < patch.samples.size(); ++i)
            std::tie(patch.probes[i], patch.deltas[i]) = evaluate(patch.samples[i]);
        auto inside = patch.inside;
        if (inside)
            *inside += t * patch.motion;
        if (patch.continuous)
            patch.shape->predict(patch.positions, patch.moves, patch.bounds, patch.probes, patch.deltas, patch.hits,
                                 patch.radius, patch.thickness, {});
        else
            patch.shape->contacts(patch.positions, patch.bounds, patch.probes, patch.hits, patch.radius,
                                  patch.thickness, inside, patch.reverse);
        rows(patch, patch.samples, h, t, state, false);
        if (patch.outer.empty())
            return;
        patch.probes.resize(patch.outer.size());
        patch.deltas.resize(patch.outer.size());
        for (size_t i = 0; i < patch.outer.size(); ++i)
            std::tie(patch.probes[i], patch.deltas[i]) = evaluate(patch.outer[i]);
        patch.shape->predict(patch.positions, patch.moves, patch.bounds, patch.probes, patch.deltas, patch.hits,
                             patch.outerRadius, 0, inside);
        rows(patch, patch.outer, h, t, state, true);
        patch.probes.resize(patch.samples.size());
        patch.deltas.resize(patch.samples.size());
    }

    void rows(Patch& patch, std::span<const Range> probes, float h, float t, std::span<const MotionSample> state,
              bool exterior) {
        struct Contact {
            articulation::SkinShape::Hit hit;
            Range range;
            Vec3 position, move;
        };
        std::vector<Contact> contacts(loads.size() + (drives ? drives->count() : 0));
        for (size_t i = 0; i < probes.size(); ++i) {
            const auto hit = patch.hits[i];
            const auto sample = probes[i];
            if (hit.depth <= 0)
                continue;
            int body = -1;
            float strongest = 0;
            const auto consider = [&](Range span, float factor) {
                for (auto j = span.first; j < span.first + span.count; ++j) {
                    const auto& w = weights[j];
                    const auto share = factor * w.value;
                    if ((w.body >= 0 || w.motor >= 0) && share > strongest) {
                        body = w.body >= 0 ? w.body : int(loads.size()) + w.motor;
                        strongest = share;
                    }
                }
            };
            if (!exterior)
                consider(sample, 1);
            // Animated points may instead load a deformable support.
            if (body < 0)
                for (int k = 0; k < 3; ++k)
                    consider(patch.vertices[hit.face[k]], hit.barycentric[k]);
            // A guide capsule on this carrier already supplies pressure
            // and its reaction. Only fill uncovered parts of the sheet.
            if (exterior && body >= 0 && size_t(body) < loads.size() && loads[body].weight > 1.e-8f)
                continue;
            if (body >= 0 && hit.depth > contacts[body].hit.depth)
                contacts[body] = {hit, sample, patch.probes[i], patch.deltas[i]};
        }
        for (const auto& c : contacts) {
            const auto& hit = c.hit;
            if (hit.depth <= 0)
                continue;
            const size_t first = shares.size();
            const auto radius = exterior ? patch.outerRadius : patch.radius;
            float depth = hit.depth;
            if (hit.swept) {
                depth = radius;
                for (int k = 0; k < 3; ++k)
                    depth += hit.barycentric[k] * glm::dot(patch.positions[hit.face[k]] - c.position, hit.normal);
            }
            const auto at = c.position + hit.normal * (.5f * (depth - radius));
            const auto slot = loads.size() + pairs.size();
            bool tracked = false;
            const auto add = [&](Range span, float value) {
                for (size_t j = span.first; j < span.first + span.count; ++j) {
                    const auto& w = weights[j];
                    if (w.motor >= 0 && value * w.value != 0) {
                        // A tracked probe is on the positive side of the
                        // Jacobian. The boundary API acts on the other side.
                        drives->addMotor(slot, w.motor, at, -value * w.value);
                        tracked = true;
                    }
                    if (w.body < 0 || value * w.value == 0)
                        continue;
                    size_t k = first;
                    while (k < shares.size() && shares[k].body != size_t(w.body))
                        ++k;
                    if (k == shares.size())
                        shares.push_back({size_t(w.body), 0, {}});
                    auto& term = shares[k];
                    const float scale = value * w.value;
                    if (w.grant >= 0) {
                        // Sum the Jacobians first. A vertex can blend a
                        // direct writer and a grant of that same writer.
                        const auto& g = *grants[w.grant].current;
                        if (!term.torque)
                            term.torque = term.weight * torqueMatrix(at - state[w.body].pose.center);
                        const auto original = w.start + w.change * t;
                        *term.torque += scale * g.torque(g.point(original));
                        term.weight += scale * g.factor;
                    } else {
                        if (term.torque)
                            *term.torque += scale * torqueMatrix(at - state[w.body].pose.center);
                        term.weight += scale;
                    }
                }
            };
            add(c.range, 1);
            auto move = -c.move;
            for (int k = 0; k < 3; ++k) {
                const auto i = hit.face[k];
                move += patch.moves[i] * hit.barycentric[k];
                add(patch.vertices[i], -hit.barycentric[k]);
            }
            pairs.push_back({first, shares.size() - first, at, hit.normal, move / h, depth, patch.friction,
                             patch.stiffness, patch.dissipation});
            if (tracked) {
                drives->normalize(slot, 1);
                pairs.back().tracked = slot;
            }
        }
    }

    void sample(std::span<const MotionSample> state, float t, float fraction, float h,
                SpringReport3D& report) override {
        pressures.clear();
        springs::sampleContacts(volumes, starts, ends, t, fraction);
        if (drives)
            drives->sample(volumes, t, fraction, h);
        for (auto& g : grants)
            g.sample(state[g.body].pose, t, fraction);
        const auto evaluate = [&](Range p) {
            Vec3 point(0), dp(0);
            for (size_t j = p.first; j < p.first + p.count; ++j) {
                const auto& w = weights[j];
                auto at = w.start + w.change * t;
                auto move = w.change * fraction;
                if (w.motor >= 0)
                    drives->movePoint(w.motor, at, move);
                if (w.grant >= 0) {
                    const auto& b = state[w.body];
                    const auto& g = grants[w.grant];
                    const auto x = g.current->point(at);
                    const auto velocity = b.velocity * g.shift + glm::transpose(g.current->torque(x)) * b.spin;
                    point += x * w.value;
                    dp += (g.next->point(at + move) - x + h * velocity) * w.value;
                } else if (w.body < 0) {
                    point += at * w.value;
                    dp += move * w.value;
                } else {
                    const auto& b = state[w.body];
                    const auto r = b.pose.rotation * at;
                    point += (b.pose.center + r) * w.value;
                    dp += ((b.velocity + glm::cross(b.spin, r)) * h + b.pose.rotation * move) * w.value;
                }
            }
            return std::pair{point, dp};
        };
        pairs.clear();
        shares.clear();
        capsuleContacts(evaluate, h, report);
        for (auto& patch : patches)
            pairContacts(patch, evaluate, h, t, state);
    }

    void capsuleContacts(const auto& evaluate, float h, SpringReport3D& report) {
        if (particles.empty())
            return;
        springs::ContactGrid grid;
        grid.build(volumes, mask, 1);
        std::fill(loads.begin(), loads.end(), Load{});
        for (const auto& p : particles) {
            const auto [point, dp] = evaluate({p.first, p.count, {}});
            const Vec3 end = point + dp;
            auto active = grid.query(glm::min(point, end) - p.radius, glm::max(point, end) + p.radius, p.mask);
            if (!active)
                continue;
            float depth = 0, friction = 0;
            Vec3 push(0), velocity(0);
            bool crossing = false;
            size_t capsule = 0;
            float compression = 0;
            for (; active; active &= active - 1) {
                const size_t id = std::countr_zero(active);
                const auto& c = volumes[id];
                const float radius = c.radius + p.radius;
                // Relative closest approach includes motion of both capsule
                // endpoints and of the weighted point, even between ticks.
                const bool continuous = sweep & (uint64_t(1) << id);
                const auto hit = continuous ? springs::approach(c.a, c.ab, c.inv, c.da, c.dab, point, dp)
                                            : springs::approach(c.a, c.ab, c.inv, Vec3(0), Vec3(0), point, Vec3(0));
                const float d2 = length2(hit.delta);
                if (d2 >= radius * radius)
                    continue;
                const float overlap = radius - std::sqrt(d2);
                if (overlap <= depth)
                    continue;
                const auto inward = c.inside - hit.axis;
                if (length2(inward) < 1.e-12f)
                    continue;
                const auto n = glm::normalize(inward);
                const float along = glm::dot(n, hit.delta);
                const Vec3 tangent = hit.delta - n * along;
                const auto normal = glm::normalize(n * (std::max(0.f, along) + std::max(c.wrap, 1.e-6f)) + tangent);
                depth = overlap;
                if (drives) {
                    // A back-facing sample can require a one-sided layer
                    // correction. Transfer only the compressive part of
                    // the contact, never a pull from that correction.
                    capsule = id;
                    compression = std::max(0.f, glm::dot(normal, hit.delta) / std::sqrt(std::max(d2, 1.e-12f)));
                }
                push = normal * depth;
                // approach reports relative travel at the swept material
                // coordinate, which need not be nearest on the initial axis.
                velocity = (continuous ? hit.travel + dp : c.travel(hit.axis)) / h;
                friction = c.friction;
                crossing = hit.t > 0 && hit.t < 1 && distance2(point, c.a, c.ab) >= radius * radius &&
                           distance2(end, c.a + c.da, c.ab + c.dab) >= radius * radius;
            }
            if (depth <= 0)
                continue;
            if (crossing)
                ++report.surfaceSweeps;
            float norm = 0;
            for (size_t j = p.first; j < p.first + p.count; ++j)
                norm += weights[j].value * weights[j].value;
            for (size_t j = p.first; j < p.first + p.count; ++j) {
                const auto& w = weights[j];
                if (!w.free)
                    continue;
                auto& load = loads[w.body];
                const float weight = w.value * depth;
                load.point += point * weight;
                load.separation += push * weight;
                load.velocity += velocity * weight;
                // A small influence on the edge of a rigid panel cannot
                // take its entire impact. Bound each driver's contribution.
                load.share += weight * std::min(1.f, w.value / norm);
                load.friction += friction * weight;
                load.weight += weight;
                if (drives && compression > 0)
                    drives->add(w.body, capsule, point, weight * compression);
            }
        }
        // A tessellation change or UV split must not multiply the impulse.
        for (size_t i = 0; i < loads.size(); ++i) {
            const auto& l = loads[i];
            if (l.weight > 1.e-8f) {
                if (drives)
                    drives->normalize(i, l.weight);
                pressures.push_back({i, l.point / l.weight, l.separation / l.weight, l.velocity / l.weight,
                                     l.friction / l.weight, l.share / l.weight});
            }
        }
    }
};
} // namespace

std::unique_ptr<articulation::Surface> rigidPressure(const Pose& source, SpringPose& next, RigidPose& pose,
                                                     const SpringPose* prior, glm::quat rotation) {
    return std::make_unique<SkinPressure>(source, next, pose, prior, rotation);
}
} // namespace ifscape::animation
