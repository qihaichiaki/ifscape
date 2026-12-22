#include "spring_contact.hpp"
#include "../physics/particle_contacts.hpp"

namespace ifscape::animation::springs {
void prepareContacts(std::vector<Capsule>& colliders, const SpringPose& state, const SpringPose* prior,
                     float scale, float h, int iterations) {
    for (size_t i = 0; i < colliders.size(); ++i) {
        const auto& shape = state.profile->capsules[i];
        auto& c = colliders[i];
        c.radius = shape.radius * scale;
        c.wrap = shape.wrap * scale;
        c.guided = shape.inside.has_value();
        c.friction = prior ? shape.friction : 0;
        c.softness = shape.contactHalfLife / std::max(h, 1.e-7f);
        // Distribute the prescribed time to close across all passes.
        c.stiffness = shape.contactHalfLife > 0
            ? 1 - std::exp2(-h / (shape.contactHalfLife * float(iterations))) : 1;
    }
}

void sampleContacts(std::vector<Capsule>& colliders, const SpringPose& state, const SpringPose* prior,
                    float t, float fraction) {
    sampleContacts(colliders, prior ? prior->colliders : state.colliders, state.colliders, t, fraction);
}
void sampleContacts(std::vector<Capsule>& colliders, std::span<const SpringPose::Segment> starts,
                    std::span<const SpringPose::Segment> ends, float t, float fraction) {
    for (size_t i = 0; i < colliders.size(); ++i) {
        const auto& end = ends[i];
        const auto& begin = starts[i];
        auto& c = colliders[i];
        c.a = glm::mix(begin.a, end.a, t);
        c.ab = glm::mix(begin.b, end.b, t) - c.a;
        c.inside = glm::mix(begin.inside, end.inside, t);
        c.da = (end.a - begin.a) * fraction;
        c.dab = (end.b - begin.b) * fraction - c.da;
        c.inv = 1 / std::max(glm::dot(c.ab, c.ab), 1.e-12f);
        c.lo = glm::min(c.a, c.a + c.ab) - c.reach(0);
        c.hi = glm::max(c.a, c.a + c.ab) + c.reach(0);
    }
}

void ContactGrid::build(const std::vector<Capsule>& capsules, uint64_t mask, float horizon, bool swept) {
    Vec3 lo(1.e20f), hi(-1.e20f);
    std::array<Vec3, 64> start, end;
    for (auto active = mask; active; active &= active - 1) {
        const auto i = std::countr_zero(active);
        const auto& c = capsules[i];
        start[i] = c.lo;
        end[i] = c.hi;
        const auto include = [&](float time) {
            const Vec3 a = c.a + c.da * time;
            const Vec3 b = c.a + c.ab + (c.da + c.dab) * time;
            start[i] = glm::min(start[i], glm::min(a, b) - c.reach(0));
            end[i] = glm::max(end[i], glm::max(a, b) + c.reach(0));
        };
        if (horizon != 0)
            include(horizon);
        if (swept)
            include(-1);
        lo = glm::min(lo, start[i]);
        hi = glm::max(hi, end[i]);
    }
    for (int i = 0; i < 3; ++i) {
        auto& s = slabs[i];
        s.origin = lo[i];
        s.scale = count / std::max(1.e-6f, hi[i] - lo[i]);
        s.lower.fill(0);
        s.upper.fill(0);
        for (auto active = mask; active; active &= active - 1) {
            const auto j = std::countr_zero(active);
            s.lower[s.bin(start[j][i])] |= uint64_t(1) << j;
            s.upper[s.bin(end[j][i])] |= uint64_t(1) << j;
        }
        for (int j = 1; j < count; ++j) {
            s.lower[j] |= s.lower[j - 1];
            s.upper[count - 1 - j] |= s.upper[count - j];
        }
    }
}

// Project a moving point onto a moving segment, then take one refinement
// step at the predicted time. Extrapolate only in relative coordinates.
Sweep approach(Vec3 a, Vec3 ab, float inv, Vec3 da, Vec3 dab, Vec3 p, Vec3 dp) {
    const float u = std::clamp(glm::dot(ab, p - a) * inv, 0.f, 1.f);
    const Vec3 path = (da - dp) + u * dab;
    const float t = std::clamp(glm::dot(p - (a + u * ab), path) / std::max(1.e-12f, glm::dot(path, path)), 0.f, 1.f);
    const Vec3 edge = ab + t * dab;
    const Vec3 v = p - a + t * (dp - da);
    const float s = std::clamp(glm::dot(edge, v) / std::max(1.e-12f, glm::dot(edge, edge)), 0.f, 1.f);
    return {a + s * ab, v - s * edge, (da - dp) + s * dab, t};
}

namespace {
float envelope(Vec3 delta, Vec3 inward, float r, float curve) {
    const float d2 = glm::dot(delta, delta);
    const float fade = std::clamp(2 - d2 / (curve * curve), 0.f, 1.f);
    const float along = glm::dot(inward, delta);
    return (r - along - .5f * (d2 - along * along) / curve) * fade * fade * (3 - 2 * fade);
}
} // namespace

// Reduce a unilateral contact to its angular derivative about a parent
// frame axis. The limb yields in one direction while retaining the swing
// arc. Compare with the uncorrected pose each tick so that
// the hinge never integrates its own avoidance as a new animation.
void react(SpringPose& state, Pose& pose, const SpringPose* prior, float seconds) {
    const auto& spec = *state.profile;
    const auto point = [&](size_t i, Vec3 local) {
        return Vec3(pose.matrices.at(i) * Vec4(local, 1));
    };
    state.animated.resize(spec.capsules.size());
    for (size_t i = 0; i < spec.capsules.size(); ++i) {
        const auto& c = spec.capsules[i];
        state.animated[i] = {point(c.first, c.a), point(c.last, c.b),
                             c.inside ? point(*c.inside, c.insideOffset) : Vec3(0)};
    }
    struct Sample { Vec3 p, dp; float radius, resistance{1}; };
    std::vector<std::vector<Sample>> samples(spec.groups.size() + spec.probeSets.size());
    // Use the moving attachment before contact displacement. A yielding
    // ornament should not feed its own recoil back into limb prediction.
    for (size_t i = 0; i < spec.probeSets.size(); ++i) {
        auto& patch = samples[spec.groups.size() + i];
        patch.reserve(spec.probeSets[i].size());
        for (const auto& p : spec.probeSets[i]) {
            const auto target = point(p.node, p.offset);
            const auto delta = prior ? target - prior->probes[state.probes.size()] : Vec3(0);
            patch.push_back({target, delta, p.radius, p.resistance});
            state.probes.push_back(target);
        }
    }
    for (size_t i = 0; i < spec.links.size(); ++i) {
        const auto& link = spec.links[i];
        const auto& group = spec.groups[link.group];
        if (group.surfaces.empty())
            continue;
        const Vec3 target = link.child ? Vec3(pose.matrices[*link.child][3]) : point(link.node, link.tip);
        const Vec3 offset = prior ? prior->toModel * prior->joints[i].offset : Vec3(0);
        const Vec3 delta = prior ? target - prior->toModel * prior->joints[i].target : Vec3(0);
        // Sample both the current drape and its restoring configuration.
        // Extrapolating the latter excludes contact recoil from prediction.
        samples[link.group].push_back({target + .5f * offset, delta, group.surfaceRadius.value_or(link.radius)});
    }
    state.hinges.resize(spec.reactions.size());
    for (size_t i = 0; i < spec.reactions.size(); ++i) {
        const auto& r = spec.reactions[i];
        const auto pivot = Vec3(pose.matrices[r.node][3]);
        const auto direction = r.parent < 0 ? r.axis : glm::mat3(pose.matrices[r.parent]) * r.axis;
        if (!(glm::length(direction) > 1.e-6f))
            throw std::invalid_argument("spring3D collapsed reaction axis");
        const auto axis = glm::normalize(direction);
        const auto horizon = std::min(8.f, r.lead / std::max(seconds, 1.e-7f));
        float demand = 0;
        for (auto [id, group] : r.pairs) {
            const auto& capsule = spec.capsules[id];
            const auto& c = state.animated[id];
            const auto& old = prior ? prior->animated[id] : c;
            const Vec3 ab = c.b - c.a;
            const Vec3 da = (c.a - old.a) * horizon;
            const Vec3 dab = (c.b - old.b) * horizon - da;
            const float inv = 1 / std::max(glm::dot(ab, ab), 1.e-12f);
            const Vec3 lo = glm::min(glm::min(c.a, c.b), glm::min(c.a + da, c.b + da + dab));
            const Vec3 hi = glm::max(glm::max(c.a, c.b), glm::max(c.a + da, c.b + da + dab));
            for (const auto& sample : samples[group]) {
                const float radius = capsule.radius + sample.radius;
                const float curve = radius + capsule.wrap;
                const Vec3 end = sample.p + sample.dp * horizon;
                if (glm::any(glm::lessThan(glm::max(sample.p, end), lo - 1.415f * curve)) ||
                    glm::any(glm::greaterThan(glm::min(sample.p, end), hi + 1.415f * curve)))
                    continue;
                const auto hit = approach(c.a, ab, inv, da, dab, sample.p, sample.dp * horizon);
                if (glm::dot(hit.delta, hit.delta) >= 2 * curve * curve)
                    continue;
                const Vec3 toward = c.inside - hit.axis;
                if (glm::dot(toward, toward) < 1.e-12f)
                    continue;
                const Vec3 n = glm::normalize(toward);
                const Vec3 tangent = glm::cross(axis, hit.axis - pivot);
                const float gain = -glm::dot(n, tangent);
                if (gain <= 0)
                    continue;
                const float forecast = (1 - hit.t * hit.t) * envelope(hit.delta, n, radius, curve);
                const float now = envelope(sample.p - hit.axis, n, radius, curve);
                const float lever = gain / (gain * gain + curve * curve);
                // Scale by travel across the contact footprint, including
                // relative rotation of the two endpoints. A slow brushing
                // contact and a fast impact need not share the same load.
                const auto speed = glm::smoothstep(.5f, 2.f, glm::length(hit.travel) / curve);
                const auto share = glm::mix(r.share * sample.resistance, r.impactShare, speed);
                demand = std::max(demand, share * lever * std::max(now, forecast));
            }
        }
        // Exact critically damped response at a constant target. Releasing
        // the contact can be slower than absorbing an incoming impact.
        auto& hinge = state.hinges[i];
        const float goal = std::min(r.limit, demand);
        if (prior) {
            const auto& old = prior->hinges[i];
            const float x = old.angle - goal;
            const float omega = x < 0 ? r.omega : r.release;
            const float k = std::exp(-seconds * omega);
            const float change = seconds * (old.speed + omega * x);
            const float next = goal + k * (x + change);
            hinge.angle = std::clamp(next, 0.f, r.limit);
            hinge.speed = hinge.angle == next ? k * (old.speed - omega * change) : 0;
        } else {
            hinge.angle = goal;
        }
        hinge.correction = glm::mat4_cast(glm::angleAxis(hinge.angle, axis));
        hinge.correction[3] = Vec4(pivot - glm::mat3(hinge.correction) * pivot, 1);
        state.report.maxDeflection = std::max(state.report.maxDeflection, glm::degrees(hinge.angle));
    }
    applyReactions(state, pose);
}

void applyReactions(const SpringPose& state, Pose& pose) {
    for (const auto binding : state.profile->reacting) {
        auto& m = pose.matrices.at(binding.node);
        m = state.hinges[binding.link].correction * m;
    }
}

void anticipate(const SpringProfile& spec, std::vector<Particle>& particles, const std::vector<Capsule>& capsules,
                float scale, float h) {
    ContactGrid grid;
    grid.build(capsules, spec.surfaceMask, spec.lead / std::max(1.e-7f, h));
    for (size_t i = 0; i < particles.size(); ++i) {
        const auto& link = spec.links[i];
        const auto& group = spec.groups[link.group];
        if (group.lead <= 0)
            continue;
        auto& p = particles[i];
        const float horizon = group.lead / std::max(1.e-7f, h);
        const float radius = group.surfaceRadius.value_or(link.radius) * scale;
        Vec3 push(0), travel(0);
        float best = 0;
        const auto to = p.tip + (p.tip - p.previous) * horizon;
        auto candidates = grid.query(glm::min(p.tip, to) - 1.415f * radius, glm::max(p.tip, to) + 1.415f * radius,
                                     group.surfaceMask);
        for (; candidates; candidates &= candidates - 1) {
            const auto index = std::countr_zero(candidates);
            const auto& c = capsules[index];
            if (!c.guided)
                continue;
            const auto hit = approach(c.a, c.ab, c.inv, c.da * horizon, c.dab * horizon, p.tip,
                                      (p.tip - p.previous) * horizon);
            const Vec3 inward = c.inside - hit.axis;
            if (hit.t <= 0 || hit.t >= 1 || glm::dot(inward, inward) < 1.e-12f)
                continue;
            const Vec3 n = glm::normalize(inward);
            const float r = radius + c.radius;
            const float depth = envelope(hit.delta, n, r, r + c.wrap);
            // Distribute a speculative correction over the remaining
            // substeps. Physical surface contact takes over at impact.
            const float gain = (1 - hit.t) / (1 + horizon * hit.t + 1.442695f * c.softness);
            const float distance = gain * depth;
            if (distance > best) {
                best = distance;
                push = distance * n;
                travel = c.travel(hit.axis);
            }
        }
        if (best > 0) {
            p.tip += push;
            p.record(push, travel);
        }
    }
}

namespace {
// A strand shares a movable endpoint with the previous link or starts
// at a pin. Distribute at the actual witness, using the same inverse
// mass weighting for static and swept contacts.
struct Strand {
    Particle* parent;
    float radius, ratio;
    Vec3 start(const Particle& tip) const { return parent ? parent->tip : tip.source; }
    Vec3 from(const Particle& tip) const { return parent ? parent->previous : tip.previousSource; }
    void displace(Particle& end, float t, Vec3 push, Vec3 motion, float friction) const {
        const float s = 1 - t;
        // Very near a fixed anchor no finite displacement of the free
        // end resolves the contact. Bound that lever's gain continuously.
        const Vec3 impulse = push / std::max(parent ? 0.f : .25f, s * s * ratio + t * t);
        if (parent && s > 0) {
            const Vec3 x = (s * ratio) * impulse;
            parent->tip += x;
            parent->record(x, motion, friction);
        }
        end.tip += t * impulse;
        end.record(t * impulse, motion, friction);
    }
};
Strand strand(const SpringProfile& spec, std::vector<Particle>& particles, size_t i, float scale) {
    const auto& link = spec.links[i];
    if (link.parent && spec.links[*link.parent].child == link.node) {
        const auto& parent = spec.links[*link.parent];
        return {&particles[*link.parent], parent.radius * scale,
                spec.groups[link.group].mass / spec.groups[parent.group].mass};
    }
    return {nullptr, link.radius * scale, 0};
}
} // namespace

// A fast narrow obstacle can pass entirely through a moving particle
// between two projections. Reuse the engine's continuous capsule query
// for the earliest impact, including rotation of the obstacle's axis.
void sweep(const SpringProfile& spec, std::vector<Particle>& particles, const std::vector<Capsule>& capsules,
           float scale, float h, SpringReport3D& report) {
    ContactGrid grid;
    const auto steps = [h](float time) { return std::min(8.f, time / std::max(h, 1.e-7f)); };
    grid.build(capsules, spec.sweepMask, steps(spec.prediction), true);
    for (size_t i = 0; i < particles.size(); ++i) {
        const auto& link = spec.links[i];
        const auto& group = spec.groups[link.group];
        if (!group.sweepMask)
            continue;
        auto& p = particles[i];
        const auto edge = strand(spec, particles, i, scale);
        const float lead = steps(group.prediction);
        const Vec3 path = p.tip - p.previous;
        const Vec3 to = p.tip + path * lead;
        Vec3 lo = glm::min(p.previous, to), hi = glm::max(p.previous, to);
        float extent = std::max(link.radius, group.surfaceRadius.value_or(0)) * scale;
        if (group.edgeContact) {
            const Vec3 projected = edge.start(p) + (edge.start(p) - edge.from(p)) * lead;
            lo = glm::min(lo, glm::min(edge.from(p), projected));
            hi = glm::max(hi, glm::max(edge.from(p), projected));
            extent = std::max(extent, edge.radius);
        }
        auto candidates = grid.query(lo - extent, hi + extent, group.sweepMask);
        float first = 1, along = 1;
        Vec3 push(0), motion(0);
        float friction = 0;
        for (; candidates; candidates &= candidates - 1) {
            const auto id = std::countr_zero(candidates);
            const auto& c = capsules[id];
            const bool panel = (group.surfaceMask & (uint64_t(1) << id)) != 0;
            const bool segment = group.edgeContact && !panel;
            const auto x0 = segment ? edge.from(p) : p.previous;
            const auto x1 = segment ? edge.start(p) : p.tip;
            const float margin = (panel ? group.surfaceRadius.value_or(link.radius) : link.radius) * scale;
            const float r = (segment ? std::max(margin, edge.radius) : margin) + c.radius;
            const Vec3 va = path - c.da, vb = va - c.dab;
            float speed2 = std::max(glm::dot(va, va), glm::dot(vb, vb));
            if (segment) {
                const Vec3 u = x1 - x0 - c.da, v = u - c.dab;
                speed2 = std::max(speed2, std::max(glm::dot(u, u), glm::dot(v, v)));
            }
            // Short motion stays in the ordinary projection's contact
            // band. The expensive feature sweep is reserved for fast pairs.
            if (speed2 * (1 + lead) * (1 + lead) < .25f * r * r)
                continue;
            const Vec3 a = c.a - c.da, ab = c.ab - c.dab;
            // Split the combined radius equally to allow zero-thickness
            // guides. Only the fraction and normal depend on the sum.
            const float half = .5f * r;
            const auto end = c.a + c.da * lead;
            const auto hit = contact3D({x0, p.previous, half}, {x1 + (x1 - x0) * lead, to, half},
                                       {a, a + ab, half}, {end, end + c.ab + c.dab * lead, half});
            if (!hit || hit->fraction >= first || hit->depth > 0)
                continue;
            const float time = hit->fraction * (1 + lead);
            float t = 1;
            if (segment) {
                const Vec3 base = glm::mix(x0, x1, time);
                const Vec3 linkAxis = glm::mix(p.previous, p.tip, time) - base;
                const Vec3 arm = hit->point + hit->normal * half - base;
                t = std::clamp(glm::dot(linkAxis, arm) / std::max(1.e-12f, glm::dot(linkAxis, linkAxis)), 0.f, 1.f);
            }
            const Vec3 axis = ab + c.dab * time;
            const Vec3 travelEdge = glm::mix(x1 - x0, path, t);
            const Vec3 at = glm::mix(x0, p.previous, t) - a + (travelEdge - c.da) * time;
            const float u = std::clamp(glm::dot(axis, at) / std::max(1.e-12f, glm::dot(axis, axis)), 0.f, 1.f);
            const Vec3 normal = hit->normal;
            if (c.guided && glm::dot(normal, c.inside - (c.a + c.ab * u)) < 0)
                continue;
            const Vec3 travel = c.da + u * c.dab;
            const float closing = glm::dot(travel - travelEdge, normal);
            if (closing <= 0)
                continue;
            first = hit->fraction;
            along = t;
            motion = travel;
            friction = c.friction;
            // Pre-accelerate free fabric into a fast moving surface's
            // normal velocity. Preserve the full minimum CCD correction
            // inside this substep and fade uncertain future impulses out.
            const float gain = std::max(1 - time, .5f * (1 - first) * (1 - first));
            push = (gain * closing) * normal;
        }
        if (first < 1) {
            edge.displace(p, along, push, motion, friction);
            ++report.sweepContacts;
        }
    }
}

// A long fitted strand has a low-frequency mode rotating about its root.
// Resolve a share of the contact in that mode first. A constrained tip can
// then lift the links upstream even when it cannot gain any more clearance
// by bending its own short segment. Use a damped angular Jacobian for the
// whole column, leaving the residual for the ordinary local projections.
void support(const SpringProfile& spec, std::vector<Particle>& particles, const std::vector<Capsule>& capsules,
             std::span<Load> loads, float scale) {
    for (auto index : spec.supported) {
        const auto& link = spec.links[index];
        auto& load = loads[link.root];
        if (index == link.root)
            load = {};
        const auto& p = particles[index];
        const Vec3 radius = p.tip - particles[link.root].source;
        for (auto id : spec.groups[link.group].supports) {
            const auto& c = capsules[id];
            const Vec3 delta = c.contact(p.tip, link.radius * scale, p.axis);
            if (delta == Vec3(0))
                continue;
            const float d = glm::length(delta);
            const Vec3 jacobian = glm::cross(radius, delta / d);
            const float shortfall = d - glm::dot(jacobian, load.turn);
            if (shortfall <= 0)
                continue;
            const auto k = spec.capsules[id].support;
            const float weight = k * shortfall;
            load.turn += jacobian * (weight / (glm::dot(jacobian, jacobian) + c.radius * c.radius));
            load.motion += weight * c.travel(p.tip);
            load.weight += weight;
        }
    }
    for (auto index : spec.supported) {
        const auto root = spec.links[index].root;
        auto load = loads[root];
        const auto share = [&](const std::optional<size_t>& neighbour) {
            if (neighbour) {
                const auto& adjacent = loads[*neighbour];
                load.turn += .25f * (adjacent.turn - loads[root].turn);
                load.motion += .25f * adjacent.motion;
                load.weight += .25f * adjacent.weight;
            }
        };
        share(spec.links[root].left);
        share(spec.links[root].right);
        if (load.weight <= 0)
            continue;
        auto& p = particles[index];
        const Vec3 arm = p.tip - particles[root].source;
        const auto rotation = glm::normalize(glm::quat(2.f, load.turn.x, load.turn.y, load.turn.z));
        const auto delta = rotation * arm - arm;
        p.tip += delta;
        p.record(delta, load.motion / load.weight);
    }
}

// Resolve the nearest point on the entire segment, including the first
// strand between the fixed pin and the first simulated particle.
void edges(const SpringProfile& spec, std::vector<Particle>& particles, const std::vector<Capsule>& capsules,
           float scale, SpringReport3D& report) {
    for (size_t i = 0; i < particles.size(); ++i) {
        const auto& link = spec.links[i];
        const auto& group = spec.groups[link.group];
        if (!group.edgeContact)
            continue;
        auto& end = particles[i];
        const auto edge = strand(spec, particles, i, scale);
        const float radius = link.radius * scale;
        for (auto index : group.colliders) {
            const auto& c = capsules[index];
            const Vec3 start = edge.start(end);
            const auto extent = std::max(radius, edge.radius);
            const auto pad = c.reach(extent) - c.reach(0);
            if (glm::any(glm::lessThan(glm::max(start, end.tip) + pad, c.lo)) ||
                glm::any(glm::greaterThan(glm::min(start, end.tip) - pad, c.hi)))
                continue;
            SurfaceContact gap;
            if (!capsuleEdge(c.a, c.a + c.ab, c.reach(extent), start, end.tip, gap))
                continue;
            const float t = gap.weights.y;
            // Endpoints already have their own point projections.
            if (t <= 0 || t >= 1)
                continue;
            const auto x = glm::mix(start, end.tip, t);
            const auto move = c.contact(x, glm::mix(edge.radius, radius, t), gap.normal);
            if (move != Vec3(0)) {
                edge.displace(end, t, move, c.travel(x), c.friction);
                ++report.contacts;
            }
        }
    }
}

namespace {
struct Corner {
    Vec3 point, previous;
    Push* push;
    float radius;
};
struct Hit {
    Vec3 weights, correction;
    int third{};
    float depth{};
};

void consider(const Capsule& capsule, const Corner& a, const Corner& b, const Corner& c, int third, Hit& hit) {
    const auto extent = std::max({a.radius, b.radius, c.radius});
    SurfaceContact gap;
    if (!capsuleSurface(capsule.a, capsule.a + capsule.ab, capsule.reach(extent),
                        a.point, b.point, c.point, gap))
        return;
    const auto w = gap.weights;
    const float radius = glm::dot(w, Vec3(a.radius, b.radius, c.radius));
    const Vec3 p = w.x * a.point + w.y * b.point + w.z * c.point;
    const Vec3 previous = w.x * a.previous + w.y * b.previous + w.z * c.previous;
    const auto u = std::clamp(glm::dot(capsule.ab, p - capsule.a) * capsule.inv, 0.f, 1.f);
    const auto oldAxis = (capsule.a - capsule.da) + (capsule.ab - capsule.dab) * u;
    const Vec3 incident = previous - oldAxis;
    // At a piercing or an axis crossing, the closest normal on the new
    // side points the wrong way. Recover the side of the previous witness.
    const bool crossing = glm::dot(incident, gap.normal) < 0 && glm::dot(incident, incident) > 1.e-10f;
    const Vec3 normal = crossing ? glm::normalize(incident) : gap.normal;
    Vec3 correction = capsule.contact(p, radius, normal);
    if (!capsule.guided && (crossing || gap.depth > capsule.radius + extent)) {
        const float side = glm::dot(p - capsule.a - u * capsule.ab, normal);
        const float reach = std::min(1.5f * (capsule.radius + radius), capsule.radius + radius - side);
        correction = normal * (capsule.stiffness * std::max(reach, 0.f));
    }
    const float depth = glm::dot(correction, correction);
    if (depth > hit.depth)
        hit = {w, correction, third, depth};
}
} // namespace

void surfaces(const SpringProfile& spec, std::vector<Particle>& particles, const std::vector<Capsule>& capsules,
              const ContactGrid& grid, std::span<Push> pushes, float scale, SpringReport3D& report) {
    report.surfaceContacts = 0;
    std::fill(pushes.begin(), pushes.end(), Push{});
    auto end = [&](size_t i) {
        const auto& p = particles[i];
        const auto& link = spec.links[i];
        return Corner{p.tip, p.previous, &pushes[i], spec.groups[link.group].surfaceRadius.value_or(link.radius) * scale};
    };
    auto start = [&](size_t i, bool anchored) {
        const auto& p = particles[i];
        if (anchored)
            return Corner{p.source, p.previousSource, nullptr, end(i).radius};
        return end(*spec.links[i].parent);
    };
    // A broad, directed contact is a smooth field on the material. Evaluate
    // its strongest supporting plane once per vertex, even where several
    // neighbouring capsules describe the same object. Avoid multiplying
    // the impulse by the number of triangles incident on a corner.
    for (size_t i = 0; i < particles.size(); ++i) {
        const auto& group = spec.groups[spec.links[i].group];
        if (group.surfaces.empty())
            continue;
        const auto p = end(i);
        float best = 0;
        auto candidates = grid.query(p.point - 1.415f * p.radius, p.point + 1.415f * p.radius, group.surfaceMask);
        for (; candidates; candidates &= candidates - 1) {
            const auto index = std::countr_zero(candidates);
            const auto& c = capsules[index];
            if (c.wrap <= 0)
                continue;
            const auto delta = c.contact(p.point, p.radius, particles[i].axis);
            const auto d2 = glm::dot(delta, delta);
            if (d2 > best) {
                best = d2;
                *p.push = {delta, c.travel(p.point), 1, c.friction};
            }
        }
        report.surfaceContacts += best > 0;
    }
    for (const auto& panel : spec.panels) {
        const auto& group = spec.groups[spec.links[panel.a].group];
        const auto a = end(panel.a), b = start(panel.b, panel.anchored);
        const auto c = start(panel.a, panel.anchored), d = end(panel.b);
        const float margin = 1.415f * std::max(a.radius, c.radius);
        const auto lo = glm::min(glm::min(a.point, b.point), glm::min(c.point, d.point)) - margin;
        const auto hi = glm::max(glm::max(a.point, b.point), glm::max(c.point, d.point)) + margin;
        const auto size2 = glm::dot(hi - lo - 2 * margin, hi - lo - 2 * margin);
        if (size2 <= group.footprint * scale * scale && group.footprint > 0)
            continue;
        auto candidates = grid.query(lo, hi, group.surfaceMask);
        for (; candidates; candidates &= candidates - 1) {
            const auto index = std::countr_zero(candidates);
            const auto& capsule = capsules[index];
            // Resolve the actual triangles of every narrow contact and
            // any patch wider than the diameter of the pressure footprint.
            const float r = capsule.radius + std::min(a.radius, c.radius);
            if (capsule.wrap > 0 && size2 <= 4 * r * (r + capsule.wrap))
                continue;
            if (glm::any(glm::lessThan(hi, capsule.lo)) || glm::any(glm::greaterThan(lo, capsule.hi)))
                continue;

            // A capsule spanning the diagonal produces one contact per
            // quad. Accumulate a Jacobi correction across the whole patch
            // so the response is independent of strip traversal order.
            Hit hit;
            consider(capsule, a, b, c, 0, hit);
            consider(capsule, a, b, d, 1, hit);
            if (hit.depth <= 0)
                continue;
            ++report.surfaceContacts;
            const auto& last = hit.third == 0 ? c : d;
            const Vec3 mask(a.push ? 1 : 0, b.push ? 1 : 0, last.push ? 1 : 0);
            const Vec3 w = hit.weights * mask;
            const float denom = std::max(.25f, glm::dot(w, w));
            const Vec3 motion = capsule.travel(hit.weights.x * a.point + hit.weights.y * b.point +
                                                hit.weights.z * last.point);
            const auto scatter = [&](const Corner& vertex, float weight) {
                if (vertex.push && weight > 0) {
                    vertex.push->correction += (weight / denom) * hit.correction;
                    vertex.push->motion += weight * motion;
                    vertex.push->friction += weight * capsule.friction;
                    vertex.push->weight += weight;
                }
            };
            scatter(a, w.x);
            scatter(b, w.y);
            scatter(last, w.z);
        }
    }
    for (size_t i = 0; i < particles.size(); ++i) {
        const auto& push = pushes[i];
        if (push.weight <= 0)
            continue;
        const auto delta = push.correction / std::max(1.f, push.weight);
        particles[i].record(delta, push.motion / push.weight, push.friction / push.weight);
        particles[i].tip += delta;
    }
}
} // namespace ifscape::animation::springs
