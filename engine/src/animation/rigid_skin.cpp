#include "rigid_rig.hpp"
#include "spring_contact.hpp"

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
    auto& shifts = pose.shifts;
    shifts.resize(fit.driver.size(), Vec3(0));
    if (previous && fit.release > 0) {
        const float decay = std::exp2(-seconds / fit.release);
        for (auto i : fit.order)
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
    size_t split = 0, edges = points.size();
    for (size_t i = 0; i < points.size(); ++i) {
        const auto& c = samples.contacts[i];
        auto& v = points[i];
        v.terms = arena.data() + c.first;
        for (size_t k = c.first; k < c.first + c.count; ++k) {
            const auto& w = samples.influences[k];
            const Vec4 x = source.matrices[w.node] * Vec4(w.offset, 1);
            v.posed += Vec3(pose.correction[w.node] * x) * w.weight;
            if (w.link && !(c.anchorA && w.weight < 0))
                v.add(*w.link, w.weight);
            if (!c.mask)
                v.normal += Vec3(x) * w.weight;
        }
        v.denom = c.compliance;
        for (size_t m = 0; m < v.count; ++m)
            v.denom += v.terms[m].second * v.terms[m].second;
        if (c.mask)
            ++split;
        else if (c.maxStretch > 0) {
            edges = std::min(edges, i);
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
    // External pressure first, then separate the resulting folds. Jacobi
    // within a pass prevents the order of seam vertices affecting the fit.
    const auto project = [&](size_t start, size_t end, uint64_t mask = 0) {
        if (start == end)
            return size_t(0);
        std::fill(loads.begin(), loads.end(), Pressure{});
        size_t active = 0;
        for (size_t i = start; i < end; ++i) {
            const auto& c = samples.contacts[i];
            if (mask && !(mask & c.mask))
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
            float depth = glm::length(push);
            if (depth < 1.e-6f)
                continue;
            ++active;
            if (v.denom < 1.e-6f)
                continue;
            // Project from one common pose. Duplicating a seam sample
            // cannot double the excursion of the bone under it.
            for (size_t m = 0; m < v.count; ++m) {
                const auto [j, w] = v.terms[m];
                const float weight = depth * std::abs(w);
                loads[j].sum += push * (w * weight / v.denom);
                loads[j].weight += weight;
            }
        }
        for (auto i : fit.order)
            if (loads[i].weight > 1.e-8f)
                shifts[i] += loads[i].sum / loads[i].weight;
        return active;
    };
    for (unsigned pass = 0; pass < fit.passes; ++pass) {
        auto active = guided ? project(0, split, guided) : 0;
        // Interior supports take precedence over an external pressure.
        // Enforce ordering and extra strain bounds on the resulting folds.
        if (samples.mask & ~guided)
            active += project(0, split, ~guided);
        active += project(split, edges);
        active += project(edges, points.size());
        if (!pass)
            next.report.skinContacts = active;
        if (!active)
            break;
        for (auto [a, b] : fit.edges) {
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
            if (fit.carrier[i] == i)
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
