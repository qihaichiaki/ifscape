#include "rigid_rig.hpp"
#include "spring_contact.hpp"
#include "physics/skin_shape.hpp"

namespace ifscape::animation {
namespace {
struct Pressure {
    Vec3 sum{0}, adjacent{0};
    float weight{}, neighbours{};
};
struct Sample {
    Vec3 posed{0}, normal{0};
    float gap{}, denom{};
    // The parser accepts a skinned triangle on either side. Share an
    // arena sized to the actual influence count, merging common carriers.
    std::pair<size_t, float>* terms{};
    size_t count{};

    void add(size_t j, float weight) {
        for (size_t i = 0; i < count; ++i)
            if (terms[i].first == j) {
                terms[i].second += weight;
                return;
            }
        terms[count++] = {j, weight};
    }
};
} // namespace

// A PMX collider can lie well inside a turned hem. Apply pressure to the
// actual weighted surface, using the simulation for all unconstrained motion.
// Keep this displacement out of the next physics step: a fast hand leaving a
// fold must not launch the chain by a second, purely visual impulse.
void fitRigidSkin(const Pose& source, SpringPose& next, RigidPose& pose, const RigidPose* previous, float seconds) {
    const auto& spec = *next.profile;
    const auto& fit = *spec.rigid;
    const auto& samples = spec.samples;
    const auto disabled = pose.history.disabledParts;
    const auto activeCarrier = [&](size_t i) { return fit.bindings[fit.driver[i]].filter.active(disabled); };
    auto& shifts = pose.shifts;
    shifts.resize(fit.driver.size(), Vec3(0));
    if (previous && fit.release > 0) {
        const float decay = std::exp2(-seconds / fit.release);
        for (auto i : fit.order)
            if (fit.carrier[i] == i && activeCarrier(i))
                shifts[i] = previous->shifts[i] * decay;
    }
    const auto point = [&](size_t i, Vec3 offset) {
        return Vec3(pose.correction[i] * (source.matrices[i] * Vec4(offset, 1)));
    };
    next.colliders.reserve(spec.capsules.size());
    for (const auto& c : spec.capsules)
        next.colliders.push_back(
            {point(c.first, c.a), point(c.last, c.b), c.inside ? point(*c.inside, c.insideOffset) : Vec3(0)});
    std::vector<springs::Capsule> capsules(spec.capsules.size());
    springs::ContactGrid grid;
    if (samples.mask) {
        springs::prepareContacts(capsules, next, nullptr, 1, seconds, fit.passes);
        // A margin can make up the difference between a sparse set of
        // samples and the rendered envelope. It never creates momentum.
        for (size_t i = 0; i < capsules.size(); ++i)
            capsules[i].radius += spec.capsules[i].fitMargin;
        springs::sampleContacts(capsules, next, nullptr, 1, 1);
        grid.build(capsules, samples.mask);
    }

    uint64_t guided = 0;
    for (size_t i = 0; i < capsules.size(); ++i)
        if (capsules[i].guided)
            guided |= uint64_t(1) << i;
    std::vector<Sample> points(samples.contacts.size());
    std::vector<std::pair<size_t, float>> arena(samples.influences.size());
    const auto prepare = [&](Sample& v, size_t first, size_t count, float compliance, bool normal, bool anchorA) {
        v.terms = arena.data() + first;
        for (size_t k = first; k < first + count; ++k) {
            const auto& w = samples.influences[k];
            const Vec4 x = source.matrices[w.node] * Vec4(w.offset, 1);
            v.posed += Vec3(pose.correction[w.node] * x) * w.weight;
            if (w.link && activeCarrier(*w.link) && !(anchorA && w.weight < 0))
                v.add(*w.link, w.weight);
            if (normal)
                v.normal += Vec3(x) * w.weight;
        }
        v.denom = compliance;
        for (size_t m = 0; m < v.count; ++m)
            v.denom += v.terms[m].second * v.terms[m].second;
    };
    // Linearise the signed distance on the unshifted simulation.
    // Reuse its contact plane during this tick so that an outer load
    // cannot push a sample through a thin support, changing sides.
    struct Sheet {
        const SpringProfile::Support* patch{};
        std::vector<Sample> vertices, probes;
        std::vector<Vec3> mesh, points, outer;
        std::vector<articulation::SkinShape::Bounds> bounds;
        std::vector<articulation::SkinShape::Hit> hits;
    };
    std::vector<Sheet> sheets;
    std::vector<Sample> supported;
    for (const auto& c : samples.supports) {
        if (!c.filter.active(disabled))
            continue;
        if (!c.inside && !c.fitSamples)
            continue; // pressure-only pair, no independent render displacement
        if (c.inside) {
            auto& sheet = sheets.emplace_back();
            sheet.patch = &c;
            sheet.vertices.reserve(c.vertices.size());
            sheet.probes.reserve(c.samples.size());
            sheet.outer.reserve(c.outerFit.size());
            sheet.mesh.resize(c.vertices.size());
            for (const auto& v : c.vertices)
                prepare(sheet.vertices.emplace_back(), v.first, v.count, 0, false, false);
            for (const auto& v : c.samples)
                if (v.filter.active(disabled))
                    prepare(sheet.probes.emplace_back(), v.first, v.count, c.compliance, false, false);
            sheet.points.resize(sheet.probes.size());
            // The driven envelope follows the final joint poses. It
            // resolves the visual skin only, never a second contact load.
            for (const auto& [first, count, filter] : c.outerFit) {
                if (!filter.active(disabled))
                    continue;
                Sample v;
                prepare(v, first, count, 0, false, false);
                sheet.outer.push_back(v.posed);
            }
            continue;
        }
        std::vector<Vec3> mesh;
        std::vector<articulation::SkinShape::Bounds> bounds;
        mesh.reserve(c.vertices.size());
        for (const auto& vertex : c.vertices) {
            Sample v;
            prepare(v, vertex.first, vertex.count, 0, false, false);
            mesh.push_back(v.posed);
        }
        c.shape->refit(mesh, bounds);
        std::vector<Vec3> probes;
        probes.reserve(c.samples.size());
        const auto start = supported.size();
        supported.reserve(start + c.samples.size());
        for (const auto& [first, count, filter] : c.samples) {
            if (!filter.active(disabled))
                continue;
            Sample v;
            prepare(v, first, count, c.compliance, false, false);
            if (v.count) {
                supported.push_back(v);
                probes.push_back(v.posed);
            }
        }
        std::vector<articulation::SkinShape::Hit> hits;
        c.shape->contacts(mesh, bounds, probes, hits, c.radius + fit.maxShift, c.thickness);
        size_t end = start;
        for (size_t i = 0; i < hits.size(); ++i) {
            if (hits[i].depth <= 0)
                continue;
            auto& v = supported[end++];
            v = supported[start + i];
            v.normal = hits[i].normal;
            v.gap = hits[i].depth - fit.maxShift;
        }
        supported.resize(end);
    }
    size_t split = 0, edges = points.size();
    for (size_t i = 0; i < points.size(); ++i) {
        const auto& c = samples.contacts[i];
        auto& v = points[i];
        if (c.mask)
            ++split;
        else if (c.maxStretch > 0)
            edges = std::min(edges, i);
        if (!c.filter.active(disabled))
            continue;
        prepare(v, c.first, c.count, c.compliance, !c.mask, c.anchorA);
        if (c.mask)
            continue;
        if (c.maxStretch > 0) {
            // Limit only additional strain introduced by surface pressure.
            // Never pull an unconstrained simulated edge towards the bind pose.
            v.gap = std::max(glm::length(v.posed), glm::length(v.normal) * c.maxStretch);
        } else {
            auto len = glm::length(v.normal);
            if (len > 1.e-6f) {
                v.normal /= len;
                v.gap = len * c.fraction;
            } else
                v.normal = Vec3(0);
        }
    }
    std::vector<Pressure> loads(shifts.size());
    const auto accumulate = [&](const Sample& v, Vec3 push) {
        const float depth = glm::length(push);
        if (depth < 1.e-6f || v.denom < 1.e-6f)
            return false;
        // Project from one common pose. Duplicating a seam sample
        // cannot double the excursion of the bone under it.
        for (size_t m = 0; m < v.count; ++m) {
            const auto [j, w] = v.terms[m];
            const float weight = depth * std::abs(w);
            loads[j].sum += push * (w * weight / v.denom);
            loads[j].weight += weight;
        }
        return true;
    };
    const auto apply = [&] {
        for (auto i : fit.order)
            if (loads[i].weight > 1.e-8f)
                shifts[i] += loads[i].sum / loads[i].weight;
    };
    const auto support = [&] {
        size_t active = 0;
        std::fill(loads.begin(), loads.end(), Pressure{});
        for (const auto& v : supported) {
            float depth = v.gap;
            for (size_t m = 0; m < v.count; ++m)
                depth -= glm::dot(shifts[v.terms[m].first], v.normal) * v.terms[m].second;
            if (depth > 0)
                active += accumulate(v, v.normal * depth);
        }
        apply();
        return active;
    };
    const auto shifted = [&](const Sample& v) {
        auto p = v.posed;
        for (size_t m = 0; m < v.count; ++m)
            p += shifts[v.terms[m].first] * v.terms[m].second;
        return p;
    };
    const auto separate = [&] {
        size_t active = 0;
        for (auto& surface : sheets) {
            std::fill(loads.begin(), loads.end(), Pressure{});
            const auto& c = *surface.patch;
            std::transform(surface.vertices.begin(), surface.vertices.end(), surface.mesh.begin(), shifted);
            std::transform(surface.probes.begin(), surface.probes.end(), surface.points.begin(), shifted);
            c.shape->refit(surface.mesh, surface.bounds);
            const auto fitSheet = [&](std::span<const Vec3> query, bool outside) {
                c.shape->contacts(surface.mesh, surface.bounds, query, surface.hits, outside ? c.outerRadius : c.radius,
                                  outside ? c.outerThickness : c.thickness, point(*c.inside, c.insideOffset),
                                  !outside && c.reverse);
                for (size_t i = 0; i < query.size(); ++i) {
                    const auto& hit = surface.hits[i];
                    if (hit.depth <= 0)
                        continue;
                    // Exactly the contact Jacobian of the interpolated triangle.
                    // Four vertices, each with up to 12 compacted influences.
                    std::pair<size_t, float> terms[48];
                    Sample gap;
                    gap.terms = terms;
                    const auto add = [&](const Sample& p, float value) {
                        for (size_t j = 0; j < p.count; ++j)
                            gap.add(p.terms[j].first, p.terms[j].second * value);
                    };
                    if (!outside)
                        add(surface.probes[i], 1);
                    for (int k = 0; k < 3; ++k)
                        add(surface.vertices[hit.face[k]], -hit.barycentric[k]);
                    gap.denom = c.compliance;
                    for (size_t k = 0; k < gap.count; ++k)
                        gap.denom += gap.terms[k].second * gap.terms[k].second;
                    active += accumulate(gap, hit.normal * hit.depth);
                }
            };
            fitSheet(surface.points, false);
            if (!surface.outer.empty())
                fitSheet(surface.outer, true);
            apply();
        }
        return active;
    };
    // External pressure first, then separate the resulting folds. Jacobi
    // within a pass prevents the order of seam vertices affecting the fit.
    const auto project = [&](size_t start, size_t end, uint64_t mask = 0) {
        if (start == end)
            return size_t(0);
        std::fill(loads.begin(), loads.end(), Pressure{});
        size_t active = 0;
        for (size_t i = start; i < end; ++i) {
            const auto& c = samples.contacts[i];
            if (!c.filter.active(disabled) || (mask && !(mask & c.mask)))
                continue;
            const auto& v = points[i];
            Vec3 at = v.posed;
            for (size_t k = c.first; k < c.first + c.count; ++k) {
                const auto& w = samples.influences[k];
                if (w.link)
                    at += shifts[*w.link] * w.weight;
            }
            Vec3 push;
            if (c.mask) {
                const springs::Capsule* obstacle = nullptr;
                push = springs::samplePressure(at, c.radius, c.mask & mask, grid, capsules, obstacle, true);
            } else if (c.maxStretch > 0) {
                // A short edge between two different groups of skin weights
                // can stretch visibly under localised pressure. Bound only
                // extension. Compression and folding are left unconstrained.
                const float len2 = glm::dot(at, at);
                if (len2 <= v.gap * v.gap || len2 < 1.e-12f)
                    continue;
                push = at * (v.gap / std::sqrt(len2) - 1);
            } else {
                // Restrict ordering to the normal. The sheets can slide
                // freely tangentially and separate under their own inertia.
                float separation = glm::dot(at, v.normal);
                if (separation >= v.gap)
                    continue;
                push = v.normal * (v.gap - separation);
            }
            active += accumulate(v, push);
        }
        apply();
        return active;
    };
    for (unsigned pass = 0; pass < fit.passes; ++pass) {
        auto active = guided ? project(0, split, guided) : 0;
        // Interior supports take precedence over an external pressure.
        // Enforce ordering and extra strain bounds on the resulting folds.
        if (samples.mask & ~guided)
            active += project(0, split, ~guided);
        if (!supported.empty())
            active += support();
        active += project(split, edges);
        active += separate();
        active += project(edges, points.size());
        if (!pass)
            next.report.skinContacts = active;
        if (!active)
            break;
        for (auto [a, b] : fit.edges) {
            if (!activeCarrier(a) || !activeCarrier(b))
                continue;
            loads[a].adjacent += shifts[b];
            loads[a].neighbours++;
            loads[b].adjacent += shifts[a];
            loads[b].neighbours++;
        }
        for (auto i : fit.order) {
            auto& x = shifts[i];
            const auto& l = loads[i];
            if (l.neighbours > 0 && pass + 1 < fit.passes)
                x = glm::mix(x, l.adjacent / l.neighbours, fit.smoothing);
            if (glm::dot(x, x) > fit.maxShift * fit.maxShift)
                x = glm::normalize(x) * fit.maxShift;
        }
    }
    // Resolve the response time of the surface layer independently of
    // solver iterations. Only the added pressure is interpolated. Underlying
    // rigid body translation and rotation always come from this exact tick.
    if (previous && fit.response > 0) {
        const float retained = std::exp2(-seconds / fit.response);
        for (auto i : fit.order)
            if (fit.carrier[i] == i && activeCarrier(i))
                shifts[i] = glm::mix(shifts[i], previous->shifts[i], retained);
    }
    float peak2 = 0;
    for (auto i : fit.order)
        if (fit.carrier[i]) {
            shifts[i] = shifts[*fit.carrier[i]];
            peak2 = std::max(peak2, glm::dot(shifts[i], shifts[i]));
        }
    next.report.maxShift = std::sqrt(peak2) * pose.scale;
}
} // namespace ifscape::animation
