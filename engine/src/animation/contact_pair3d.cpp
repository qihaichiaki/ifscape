#include <ifscape/contact_fit3d.hpp>
#include "contact_space.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace ifscape {
namespace {
using V = glm::dvec3;
using animation::ContactLimb;
using animation::ContactSpace;

bool finite(V v) {
    return std::isfinite(glm::dot(v, v));
}

struct Shell {
    V center;
    double inner, outer;
    bool contains(V p) const {
        const double d = glm::distance(p, center);
        const double tolerance = 1.e-9 * std::max(outer, 1.);
        return inner - tolerance <= d && d <= outer + tolerance;
    }
};

// Keep both roots planted. A fixed tip rotation translates each shoulder's
// reach shell by the socket offset. Translating again by half the requested
// span puts both shells in the space of the prop's midpoint.
Shell reach(const ContactSpace& space, const ContactLimb& limb, V halfSpan) {
    const auto& m = space.basis;
    const auto scale2 = glm::dot(m[0], m[0]);
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j <= i; ++j)
            if (std::abs(glm::dot(m[i], m[j]) - (i == j ? scale2 : 0)) > scale2 * 1.e-5)
                throw std::invalid_argument(space.id + ": contactPair3D needs a uniform world scale without shear");
    const auto scale = std::sqrt(scale2);
    return {limb.contact + halfSpan - m * limb.baseline, scale * limb.minimum, scale * limb.maximum};
}

std::pair<V, V> solve(const Shell& a, const Shell& b, V preferred) {
    if (a.contains(preferred) && b.contains(preferred))
        return {preferred, preferred};
    const auto delta = b.center - a.center;
    const auto d = glm::length(delta);
    const auto guide = preferred - a.center;
    const auto axis = d > 0 ? delta / d : glm::length(guide) > 0 ? glm::normalize(guide) : V(1, 0, 0);
    // Disjoint or wholly nested shells. Return the nearest *feasible*
    // endpoints, not an unreachable average which would stretch a limb.
    if (d > a.outer + b.outer)
        return {a.center + a.outer * axis, b.center - b.outer * axis};
    if (d == 0 && a.outer < b.inner)
        return {a.center + a.outer * axis, b.center + b.inner * axis};
    if (d + a.outer < b.inner)
        return {a.center - a.outer * axis, b.center - b.inner * axis};
    if (d + b.outer < a.inner)
        return {a.center + a.inner * axis, b.center + b.outer * axis};

    // The closest feasible point is either a radial projection onto a
    // single active boundary or a point on a two-boundary circle.
    V best(0);
    double score = std::numeric_limits<double>::infinity();
    const auto candidate = [&](V p) {
        if (!a.contains(p) || !b.contains(p))
            return;
        const auto error = glm::distance(p, preferred);
        if (error < score) {
            score = error;
            best = p;
        }
    };
    const auto radial = [&](const Shell& shell, V fallback) {
        const auto v = preferred - shell.center;
        const auto n = glm::length(v) > 0 ? glm::normalize(v) : fallback;
        candidate(shell.center + n * shell.inner);
        candidate(shell.center + n * shell.outer);
    };
    radial(a, axis);
    radial(b, -axis);
    if (d > 0) {
        auto side = guide - axis * glm::dot(guide, axis);
        if (glm::length(side) < 1.e-10) {
            const auto up = std::abs(axis.y) < .9 ? V(0, 1, 0) : V(1, 0, 0);
            side = up - axis * glm::dot(up, axis);
        }
        side = glm::normalize(side);
        for (double r : {a.inner, a.outer})
            for (double s : {b.inner, b.outer}) {
                if (d > r + s || d < std::abs(r - s))
                    continue;
                const double x = .5 * (d + (r - s) * (r + s) / d);
                const double radius = std::sqrt(std::max(0., (r - x) * (r + x)));
                candidate(a.center + axis * x + side * radius);
            }
    }
    if (!std::isfinite(score))
        throw std::invalid_argument("contactPair3D cannot resolve the intersection at this world scale");
    return {best, best};
}

// Near full extension the intersection circle opens with the square
// root of overlap. Easing from its axial midpoint avoids a lateral snap.
// In this narrow band even the innermost feasible point stays outside
// both inner radii, so interpolation preserves exact reachability.
V soften(const Shell& a, const Shell& b, V p, double width) {
    const auto d = glm::distance(a.center, b.center);
    const auto overlap = a.outer + b.outer - d;
    width = std::min({width, a.outer - a.inner, b.outer - b.inner});
    if (d == 0 || width <= 0 || overlap >= width)
        return p;
    const auto middle = glm::mix(a.center, b.center, (a.outer - overlap * .5) / d);
    return glm::mix(middle, p, glm::smoothstep(0., width, overlap));
}

PoseConstraint3D control(const ContactSpace& space, const ContactEnd3D& end, const ContactLimb& limb, V world,
                         float weight) {
    PoseConstraint3D rule;
    rule.node = end.node;
    rule.type = "reach";
    rule.target = Vec3(space.local(world));
    rule.offset = limb.offset;
    rule.weight = weight;
    if (end.pole)
        rule.pole = Vec3(space.local(*end.pole));
    rule.validate();
    return rule;
}
} // namespace

void ContactPair3D::step(const Context& c, const ContactEnd3D& a, const ContactEnd3D& b, const ContactPairTuning3D& t) {
    if (a.actor.empty() || b.actor.empty() || a.actor == b.actor)
        throw std::invalid_argument("contactPair3D needs two different actors");
    if (!(t.weight >= 0 && t.weight <= 1 && t.bias >= 0 && t.bias <= 1 && finite(t.span) &&
          (!t.center || finite(*t.center))))
        throw std::invalid_argument("contactPair3D needs finite span and center, weight and bias in [0,1]");
    if (!(t.softness >= 0 && std::isfinite(t.softness)))
        throw std::invalid_argument("contactPair3D needs finite non-negative softness");
    const ContactSpace left(c, a.actor), right(c, b.actor);
    const auto la = left.limb(a.node, a.point, a.offset), lb = right.limb(b.node, b.point, b.offset);
    const V half = V(t.span) * .5;
    const auto start = la.contact + half, finish = lb.contact - half;
    const auto preferred = t.center ? V(*t.center) : glm::mix(start, finish, double(t.bias));
    const auto firstShell = reach(left, la, half), secondShell = reach(right, lb, -half);
    auto [p, q] = solve(firstShell, secondShell, preferred);
    if (t.softness > 0 && p == q)
        p = q = soften(firstShell, secondShell, p, t.softness);
    ContactPair3D result;
    result.first = control(left, a, la, p - half, t.weight);
    result.second = control(right, b, lb, q + half, t.weight);
    result.center = Vec3((p + q) * .5);
    result.initialGap = float(glm::distance(start, finish));
    result.gap = float(glm::distance(p, q));
    result.limited = result.gap > 1.e-5f;
    if (!finite(result.center) || !std::isfinite(result.initialGap) || !std::isfinite(result.gap))
        throw std::invalid_argument("contactPair3D cannot represent the result at this world scale");
    *this = std::move(result);
}
} // namespace ifscape
