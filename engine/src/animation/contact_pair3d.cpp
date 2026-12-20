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
                throw std::invalid_argument(space.id +
                                            ": paired grips and approaches need uniform world scale without shear");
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

void ContactApproach3D::step(const Context& c, const ContactSample3D& mover,
                             const std::variant<Vec3, ContactSample3D>& target, const ContactApproachTuning3D& t) {
    if ((t.yaw && !std::isfinite(*t.yaw)) || (t.height && !std::isfinite(*t.height)) || !finite(t.span) ||
        !(t.reserve >= 0 && std::isfinite(t.reserve)))
        throw std::invalid_argument("contactApproach3D needs finite yaw, height, span and non-negative reserve");

    const auto& grip = mover.grip;
    const ContactSpace actor(c, grip.actor);
    const auto arm = actor.limb(grip.node, grip.point, grip.offset, mover.pose);
    const auto source = reach(actor, arm, V(0));
    V goal(0);
    Shell other{};
    if (auto fixed = std::get_if<Vec3>(&target)) {
        if (!finite(*fixed))
            throw std::invalid_argument("contactApproach3D needs a finite world target");
        goal = other.center = V(*fixed) - V(t.span);
    } else {
        const auto& sample = std::get<ContactSample3D>(target);
        const auto& partner = sample.grip;
        if (partner.actor == grip.actor)
            throw std::invalid_argument("contactApproach3D needs a different target actor");
        const ContactSpace owner(c, partner.actor);
        const auto limb = owner.limb(partner.node, partner.point, partner.offset, sample.pose);
        other = reach(owner, limb, -V(t.span));
        goal = limb.contact - V(t.span);
    }

    // Rotate around the mover's world origin. Turning the actual grip ray
    // avoids sidestepping when an authored reach is off the model's +Z.
    const auto horizontal = [](V v) { return std::hypot(v.x, v.z); };
    const auto angle = [](V v) { return glm::degrees(std::atan2(v.x, v.z)); };
    if (horizontal(actor.basis[2]) < 1.e-9)
        throw std::invalid_argument(grip.actor + ": contactApproach3D needs a horizontal heading");
    const auto current = angle(actor.basis[2]);
    const auto authored = arm.contact - actor.origin;
    const auto towards = goal - actor.origin;
    double rotation = 0;
    if (t.yaw)
        rotation = *t.yaw - current;
    else if (horizontal(authored) > 1.e-8 && horizontal(towards) > 1.e-8)
        rotation = angle(towards) - angle(authored);
    rotation = std::remainder(rotation, 360.);
    const double sine = std::sin(glm::radians(rotation)), cosine = std::cos(glm::radians(rotation));
    const auto rotated = [&](V v) { return V(cosine * v.x + sine * v.z, v.y, cosine * v.z - sine * v.x); };

    // The centers of two reachable shells must be neither too far apart
    // nor one inside the other's hole. At a fixed elevation the allowed
    // root positions therefore form a horizontal annulus.
    const double low = std::max({0., source.inner - other.outer, other.inner - source.outer});
    const double high = source.outer + other.outer;
    if (t.reserve > high - low)
        throw std::invalid_argument("contactApproach3D reserve exceeds the available reach");
    const auto center = other.center - rotated(source.center - actor.origin);
    const double height = t.height ? *t.height : actor.origin.y;
    const double rise = std::abs(height - center.y);
    const auto radius = [rise](double r) { return std::sqrt(std::max(0., (r - rise) * (r + rise))); };
    const double inner = radius(low), outer = radius(high - t.reserve);
    const auto project = [&](V p) {
        auto direction = p - center;
        direction.y = 0;
        const auto d = horizontal(direction);
        if (d < 1.e-9) {
            direction = -rotated(actor.basis[2]);
            direction.y = 0;
        }
        auto projected = center + glm::normalize(direction) * std::clamp(d, inner, outer);
        projected.y = height;
        return Vec3(projected);
    };
    ContactApproach3D result;
    const auto separation = glm::distance(source.center, other.center);
    result.initialGap = float(std::max({0., low - separation, separation - high}));
    result.shortfall = float(std::max(0., rise - (high - t.reserve)));
    result.limited = result.shortfall > 1.e-5f;
    const auto ideal = goal - rotated(authored);
    result.position = project(ideal);
    result.nearest = project(actor.origin);
    result.correction = float(glm::distance(V(result.position), ideal));
    result.nearestCorrection = float(glm::distance(V(result.nearest), ideal));
    result.yaw = float(std::remainder(current + rotation, 360.));
    result.turn = float(rotation);
    if (!finite(result.position) || !finite(result.nearest) || !std::isfinite(result.initialGap) ||
        !std::isfinite(result.shortfall) || !std::isfinite(result.correction) ||
        !std::isfinite(result.nearestCorrection))
        throw std::invalid_argument("contactApproach3D cannot represent the result at this world scale");
    *this = result;
}
} // namespace ifscape
