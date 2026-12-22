#include "spring_contact.hpp"

namespace ifscape::animation::springs {
namespace {
struct Term { size_t link; Vec3 gradient; };

struct Terms {
    std::vector<size_t> slots;
    std::vector<Term> loads;

    void add(size_t i, Vec3 g) {
        auto& k = slots[i];
        if (k < loads.size() && loads[k].link == i)
            loads[k].gradient += g;
        else {
            k = loads.size();
            loads.push_back({i, g});
        }
    }
};

// A virtual contact can act several centimetres away from the middle
// surface. Share the load along the warp before evaluating the effective
// mass. A Wendland C2 kernel on rest arc length gives a symmetric positive
// mobility, with no coupling between adjoining sheets or across a pin.
struct Pressure : Terms {
    std::span<Term> distribute(const SpringProfile& spec, const SpringProfile::Samples& samples,
                               std::span<const Term> terms, float& denom) {
        slots.resize(samples.warp.size());
        loads.clear();
        for (const auto& [i, g] : terms) {
            const Vec3 force = g / spec.groups[spec.links[i].group].mass;
            add(i, force);
            const float radius = samples.warp[i].spread;
            if (radius <= 0)
                continue;
            for (bool up : {true, false}) {
                size_t j = i;
                float arc = 0;
                for (;;) {
                    const auto& from = samples.warp[j];
                    const auto next = up ? from.prev : from.next;
                    if (!next)
                        break;
                    j = *next;
                    arc += up ? from.length : samples.warp[j].length;
                    if (arc >= radius)
                        break;
                    const float r = arc / radius;
                    const float s = (1 - r) * (1 - r);
                    add(j, (s * s * (1 + 4 * r)) * force);
                }
            }
        }
        for (const auto& [i, g] : terms)
            denom += glm::dot(g, loads[slots[i]].gradient);
        return loads;
    }
};

// Many sample points can press on one carrier. Project them from the
// same pose (Jacobi), then apply a pressure-weighted correction per DOF.
// Duplicating samples on a rigid ornament must not multiply its impulse.
struct Patch {
    struct Hit {
        size_t link{};
        Vec3 delta{0}, travel{0};
        float weight{}, load{}, friction{};
    };
    size_t id{};
    std::vector<Hit> hits;
    void add(size_t i, Vec3 push, Vec3 travel, const Capsule* body, float weight) {
        if (glm::dot(push, push) <= 1.e-18f)
            return;
        auto hit = std::find_if(hits.begin(), hits.end(), [i](const Hit& h) { return h.link == i; });
        if (hit == hits.end()) {
            hits.push_back({i});
            hit = hits.end() - 1;
        }
        hit->delta += weight * push;
        hit->weight += weight;
        if (body) {
            hit->travel += weight * travel;
            hit->friction += weight * body->friction;
            hit->load += weight;
        }
    }
    void flush(std::vector<Particle>& points) {
        for (auto& h : hits) {
            auto& p = points[h.link];
            const auto delta = h.delta / h.weight;
            p.tip += delta;
            if (h.load > 0)
                p.record(delta, h.travel / h.load, h.friction / h.load);
        }
        hits.clear();
    }
};

// A joint transports an off-axis sample by the shortest rotation from a
// to b. Linearize that same rotation instead of distributing a correction
// to nearby tips by distance. A sample on the back of a pivot actually
// needs the opposite tip motion.
struct Lever {
    Vec3 a, b, k, tip, pivot;
    float inv, length;
    bool valid{};

    void update(const Particle& p, Vec3 origin) {
        if (valid && p.tip == tip && pivot == origin)
            return;
        valid = true;
        a = p.axis;
        tip = p.tip;
        pivot = origin;
        const Vec3 d = tip - pivot;
        length = glm::length(d);
        b = length > .25f * p.length ? d / length : a;
        if (glm::dot(a, b) < -.995f)
            b = a;
        k = glm::cross(a, b);
        inv = 1 / (1 + glm::dot(a, b));
    }

    Vec3 transport(Vec3 arm) const {
        const Vec3 u = glm::cross(k, arm);
        return pivot + arm + u + inv * glm::cross(k, u);
    }

    // Transposed derivative of x + k cross x + (k cross (k cross x)) / (1 + a.b).
    Vec3 gradient(Vec3 arm, Vec3 n) const {
        const Vec3 u = glm::cross(k, arm);
        const Vec3 dk = glm::cross(arm, n) + inv * (glm::cross(u, n) + glm::cross(arm, glm::cross(n, k)));
        const Vec3 db = glm::cross(dk, a) - a * (inv * inv * glm::dot(n, glm::cross(k, u)));
        return (db - b * glm::dot(b, db)) / std::max(length, 1.e-6f);
    }
};

// A guide can start anywhere on a rotating parent, including across
// unkeyed helper bones. Use the same pivot as applySprings. A child
// starting at the parent's tip needs only the position of that tip.
struct Frames {
    const SpringProfile& spec;
    std::span<const Particle> particles;
    std::vector<Lever> frames{spec.links.size()};
    std::vector<size_t> path{};

    const Lever& resolve(size_t index) {
        auto i = index;
        while (const auto parent = spec.links[i].parent) {
            if (spec.links[*parent].child == spec.links[i].node)
                break;
            path.push_back(i);
            i = *parent;
        }
        const auto parent = spec.links[i].parent;
        frames[i].update(particles[i], parent ? particles[*parent].tip : particles[i].source);
        while (!path.empty()) {
            const auto child = path.back();
            path.pop_back();
            const auto arm = particles[child].source - particles[i].source;
            frames[child].update(particles[child], frames[i].transport(arm));
            i = child;
        }
        return frames[index];
    }

    void accumulate(Terms& terms, size_t i, Vec3 point, Vec3 n) const {
        // The pivot carries the residual of the load on the tip. For a
        // side branch this acts at an offset, so pull it back through the
        // parent's rotation too. A previously solved sheet is kinematic.
        for (;;) {
            const auto& link = spec.links[i];
            const auto g = frames[i].gradient(point - particles[i].source, n);
            terms.add(i, g);
            if (!link.parent)
                return;
            const auto& parent = spec.links[*link.parent];
            if (spec.groups[parent.group].soft != spec.groups[link.group].soft)
                return;
            n -= g;
            if (parent.child == link.node) {
                terms.add(*link.parent, n);
                return;
            }
            point = particles[i].source;
            i = *link.parent;
        }
    }
};
} // namespace

Vec3 samplePressure(Vec3 point, float extent, uint64_t mask, const ContactGrid& grid,
                    std::span<const Capsule> capsules, const Capsule*& pressure, bool finite) {
    const float margin = 1.415f * extent;
    auto active = grid.query(point - margin, point + margin, mask);
    Vec3 push(0);
    for (; active; active &= active - 1) {
        const auto& body = capsules[std::countr_zero(active)];
        const auto correction = body.contact(point, extent, Vec3(0, 1, 0), finite);
        if (glm::dot(correction, correction) > glm::dot(push, push)) {
            push = correction;
            pressure = body.guided ? &body : nullptr;
        }
    }
    return push;
}

size_t skinContacts(const SpringProfile& spec, const SpringProfile::Samples& samples, std::vector<Particle>& particles,
                    std::span<const Vec3> skin, std::span<float> impulses, float h,
                    const ContactGrid& grid, std::span<const Capsule> capsules, float scale) {
    if (samples.contacts.empty())
        return 0;
    size_t countActive = 0;
    const float invStep = 1 / std::max(1.e-16f, h * h);
    Pressure distributed;
    Patch patch;
    // Neighbouring vertices often share their drivers. The animated
    // source and axis stay fixed for this pass. A projection can move
    // either end of the segment, including through a parent or a patch.
    Frames frames{spec, particles};
    Terms terms;
    terms.slots.resize(spec.links.size());
    for (size_t j = 0; j < samples.contacts.size(); ++j) {
        const auto& c = samples.contacts[j];
        if (c.patch != patch.id) {
            patch.flush(particles);
            patch.id = c.patch;
        }
        auto& lambda = impulses[j];
        Vec3 rest(0), deformed(0);
        for (size_t k = 0; k < c.count; ++k) {
            const auto i = c.first + k;
            const auto& w = samples.influences[i];
            const Vec3 x = skin[i];
            rest += x * w.weight;
            Vec3 y = x;
            if (w.link) {
                const auto& lever = frames.resolve(*w.link);
                y = lever.transport(x - particles[*w.link].source);
            }
            deformed += y * w.weight;
        }
        Vec3 normal;
        float depth;
        const Capsule* pressure = nullptr;
        if (c.mask) {
            // A virtual surface point often lies beyond the plane of a
            // fabric fold. It contributes no mass or new simulation DOF.
            const auto push = samplePressure(deformed, c.radius * scale, c.mask, grid, capsules, pressure);
            depth = glm::length(push);
            if (depth < 1.e-7f)
                continue;
            normal = push / depth;
            lambda = 0;
        } else {
            const auto gap = glm::length(rest);
            if (gap <= 1.e-6f)
                continue;
            normal = rest / gap;
            depth = gap * c.fraction - glm::dot(deformed, normal);
        }
        if (depth <= 0 && lambda == 0)
            continue;

        // Contributions from adjacent skin influences can share a particle.
        // Sum them before squaring to obtain the constraint's effective mass.
        terms.loads.clear();
        for (size_t k = 0; k < c.count; ++k) {
            const auto& w = samples.influences[c.first + k];
            if (!w.link || (c.anchorA && w.weight < 0))
                continue;
            frames.accumulate(terms, *w.link, skin[c.first + k], normal * w.weight);
        }
        const float alpha = c.compliance * invStep;
        float denom = alpha;
        std::span<Term> response(terms.loads);
        if (c.mask && !samples.warp.empty()) {
            response = distributed.distribute(spec, samples, response, denom);
        } else {
            for (auto& [i, g] : response) {
                const float mass = spec.groups[spec.links[i].group].mass;
                denom += glm::dot(g, g) / mass;
                g /= mass;
            }
        }
        if (denom <= 1.e-8f)
            continue;
        const float change = std::max(-lambda, (depth - lambda * alpha) / denom);
        lambda += change;
        // Off-axis creases load the same material as the coarse surface.
        // Preserve indentation and tangential motion at the actual witness.
        const auto travel = pressure ? pressure->travel(deformed) : Vec3(0);
        for (const auto& term : response) {
            auto& point = particles[term.link];
            const auto push = term.gradient * change;
            if (patch.id) {
                patch.add(term.link, push, travel, pressure, depth * depth);
                continue;
            }
            point.tip += push;
            if (pressure)
                point.record(push, travel, pressure->friction);
        }
        countActive += lambda > 0;
    }
    patch.flush(particles);
    return countActive;
}
} // namespace ifscape::animation::springs
