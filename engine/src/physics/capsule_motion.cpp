#include <ifscape/collision3d.hpp>
#include "space.hpp"
#include "particle_contacts.hpp"
#include "contact_roots.hpp"
#include <Jolt/Physics/Collision/Shape/BoxShape.h>
#include <Jolt/Physics/Collision/CollideShape.h>
#include <glm/gtc/quaternion.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <tuple>

namespace ifscape {
namespace {
using D = glm::dvec3;
constexpr double tolerance = 1.e-7;
constexpr std::array<D, 3> axes{D(1, 0, 0), D(0, 1, 0), D(0, 0, 1)};
double length2(D v) {
    return glm::dot(v, v);
}
bool finite(Vec3 v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}
struct Gap {
    D point, normal;
    double separation;
};

// Closest pair of points between two segments. Check both endpoints of
// each segment and the unconstrained solution if it lies inside both.
Gap roundGap(D a, D b, D c, D d, double radius) {
    const D u = b - a, v = d - c, w = a - c;
    const double uu = length2(u), vv = length2(v);
    D nearA = a, nearB = c;
    double best = length2(w);
    auto consider = [&](D p, D q) {
        const double distance = length2(p - q);
        if (distance < best) {
            best = distance;
            nearA = p;
            nearB = q;
        }
    };
    if (uu > 0)
        for (const D p : {c, d})
            consider(a + u * std::clamp(glm::dot(p - a, u) / uu, 0., 1.), p);
    if (vv > 0)
        for (const D p : {a, b})
            consider(p, c + v * std::clamp(glm::dot(p - c, v) / vv, 0., 1.));
    const D cross = glm::cross(u, v);
    const double det = length2(cross);
    if (det > 1.e-24 * uu * vv) {
        const double s = glm::dot(glm::cross(v, w), cross) / det, t = glm::dot(glm::cross(u, w), cross) / det;
        if (s > 0 && s < 1 && t > 0 && t < 1)
            consider(a + s * u, c + t * v);
    }
    const double distance = std::sqrt(best);
    D n;
    if (distance > 1.e-12)
        n = (nearA - nearB) / distance;
    else if (det > 1.e-24 * uu * vv)
        n = cross / std::sqrt(det);
    else if (std::max(uu, vv) > 0) {
        const D along = glm::normalize(uu > vv ? u : v);
        n = glm::normalize(glm::cross(along, axes[std::abs(along.y) < .8 ? 1 : 2]));
    } else
        n = axes[0];
    return {nearB + radius * n, n, distance - radius};
}

// In box space squared distance is piecewise quadratic. Split the segment
// where a coordinate enters/leaves a slab; solve each interval analytically.
struct Pair {
    D segment, box;
};
Pair boxPair(D a, D dir, D half) {
    std::array<double, 8> cuts{0., 1.};
    size_t count = 2;
    for (int i = 0; i < 3; ++i)
        if (dir[i] != 0) {
            for (double plane : {-half[i], half[i]}) {
                const double t = (plane - a[i]) / dir[i];
                if (t > 0 && t < 1)
                    cuts[count++] = t;
            }
        }
    std::sort(cuts.begin(), cuts.begin() + count);
    Pair result{a, glm::clamp(a, -half, half)};
    double best = length2(result.segment - result.box);
    for (size_t k = 1; k < count && best > 0; ++k) {
        const double lo = cuts[k - 1], hi = cuts[k];
        const D mid = a + dir * ((lo + hi) * .5);
        double numerator = 0, denominator = 0;
        for (int i = 0; i < 3; ++i)
            if (std::abs(mid[i]) > half[i]) {
                numerator += dir[i] * (std::copysign(half[i], mid[i]) - a[i]);
                denominator += dir[i] * dir[i];
            }
        const D p = a + dir * (denominator > 0 ? std::clamp(numerator / denominator, lo, hi) : lo);
        const D q = glm::clamp(p, -half, half);
        const double d = length2(p - q);
        if (d < best) {
            result = {p, q};
            best = d;
        }
    }
    return result;
}
Gap boxGap(D a, D b, D half) {
    const D dir = b - a;
    const auto [p, q] = a == b ? Pair{a, glm::clamp(a, -half, half)} : boxPair(a, dir, half);
    const double distance = glm::length(p - q);
    if (distance > 1.e-12)
        return {q, (p - q) / distance, distance};
    // The inner segment intersects the box. The faces of box + segment
    // have normals along box axes and the edge/segment cross products.
    double best = std::numeric_limits<double>::max();
    D outward(0);
    const D midpoint = (a + b) * .5;
    for (const D axis : axes)
        for (const D normal : {axis, glm::cross(dir, axis)}) {
            const double size = glm::length(normal);
            if (size < 1.e-12)
                continue;
            const D n = normal / size;
            const double offset = glm::dot(midpoint, n);
            const double depth = glm::dot(half, glm::abs(n)) + .5 * std::abs(glm::dot(dir, n)) - std::abs(offset);
            if (depth < best) {
                best = depth;
                outward = offset >= 0 ? n : -n;
            }
        }
    return {boxPair(a + outward * (best + tolerance), dir, half).box, outward, -best};
}

struct Triangle {
    D p[3], normal;
    Triangle(D a, D b, D c) : p{a, b, c}, normal(glm::normalize(glm::cross(b - a, c - a))) {}
    double height(D v) const { return glm::dot(v - p[0], normal); }
    bool inside(D point) const {
        for (int i = 0; i < 3; ++i) {
            const auto edge = p[(i + 1) % 3] - p[i];
            if (glm::dot(glm::cross(edge, point - p[i]), normal) < -1.e-12)
                return false;
        }
        return true;
    }
};
// Test the closest projection onto the face, then the three finite edges.
// If the axis pierces the face, the extrusion of the triangle along the
// segment has two triangular caps and three sides. The nearest of these
// planes gives the shortest separation even near the lip of a ledge.
Gap triangleGap(D a, D b, const Triangle& f) {
    const double h = f.height(a), k = f.height(b);
    if ((h < 0 && k > 0) || (h > 0 && k < 0)) {
        const auto p = a + (b - a) * (h / (h - k));
        if (f.inside(p)) {
            const auto n = h + k >= 0 ? f.normal : -f.normal;
            const auto low = glm::dot(a - b, n) < 0 ? a : b;
            double depth = std::min(std::abs(h), std::abs(k));
            Gap best{low + depth * n, n, -depth};
            for (int i = 0; i < 3; ++i) {
                const D x = f.p[i], y = f.p[(i + 1) % 3], z = f.p[(i + 2) % 3];
                D axis = glm::cross(y - x, b - a);
                const double magnitude = glm::length(axis);
                if (magnitude < 1.e-15)
                    continue;
                axis /= magnitude;
                if (glm::dot(z - x, axis) > 0)
                    axis = -axis;
                const double d = std::max(0., glm::dot(x - a, axis));
                if (d >= depth)
                    continue;
                depth = d;
                best = {roundGap(a + d * axis, b + d * axis, x, y, 0).point, axis, -d};
            }
            return best;
        }
    } else {
        const bool first = std::abs(h) <= std::abs(k);
        const auto v = first ? a : b;
        const double d = first ? h : k;
        const auto p = v - d * f.normal;
        if (f.inside(p))
            return {p, h + k >= 0 ? f.normal : -f.normal, std::abs(d)};
    }
    auto gap = roundGap(a, b, f.p[0], f.p[1], 0);
    for (int i = 1; i < 3; ++i) {
        auto next = roundGap(a, b, f.p[i], f.p[(i + 1) % 3], 0);
        if (next.separation < gap.separation)
            gap = next;
    }
    if (gap.separation < 1.e-12)
        gap.normal = h + k >= 0 ? f.normal : -f.normal;
    return gap;
}

struct Motion {
    D a, b, va, vb;
    double r, dr;
    Motion(const Capsule3D& from, const Capsule3D& to)
        : a(from.a), b(from.b), va(D(to.a) - a), vb(D(to.b) - b), r(from.radius), dr(double(to.radius) - r) {}
    Motion(D a, D b, double radius) : a(a), b(b), va(0), vb(0), r(radius), dr(0) {}
    void local(const glm::dmat3& inverse, D origin) {
        a = inverse * (a - origin);
        b = inverse * (b - origin);
        va = inverse * va;
        vb = inverse * vb;
    }
};
void valid(const Capsule3D& shape) {
    if (!finite(shape.a) || !finite(shape.b) || !(shape.radius > 0 && std::isfinite(shape.radius)))
        throw std::invalid_argument("trace needs finite coordinates and positive radius");
}

// On the remaining interval, solve for contact with endpoints, edge
// interiors, and (for boxes) flat faces. Reject roots outside the finite
// features by measuring the true separation at each candidate time.
std::optional<Impact3D> featureContact(const Motion& m, const Motion& n, const D* half, const Triangle* face,
                                       double start) {
    using namespace contact_roots;
    const double span = 1 - start;
    const auto a = line(m.a + start * m.va, span * m.va), b = line(m.b + start * m.vb, span * m.vb);
    const double dr = m.dr + n.dr;
    const Polynomial r{{m.r + n.r + start * dr, dr * span}};
    const auto rr = r * r;
    double best = 2;
    std::optional<Impact3D> hit;
    const auto test = [&](const Polynomial& p) {
        Cuts roots;
        roots.insert(p);
        for (int i = 1; i < roots.size && roots.value[i] < best; ++i) {
            const double t = start + roots.value[i] * span;
            const auto x = m.a + m.va * t, y = m.b + m.vb * t;
            const auto gap = face   ? triangleGap(x, y, *face)
                             : half ? boxGap(x, y, *half)
                                    : roundGap(x, y, n.a + n.va * t, n.b + n.vb * t, n.r + n.dr * t);
            if (gap.separation - (m.r + m.dr * t) > tolerance)
                continue;
            hit = Impact3D{Vec3(gap.point), Vec3(gap.normal), float(t), 0};
            best = roots.value[i];
            break;
        }
    };
    if (face) {
        for (const auto* endpoint : {&a, &b}) {
            const auto height = dot(*endpoint - line(face->p[0]), line(face->normal));
            test(height - r);
            test(height + r);
        }
        for (int i = 0; i < 3; ++i)
            pair(a, b, line(face->p[i]), line(face->p[(i + 1) % 3]), rr, test);
    } else if (half) {
        for (int i = 0; i < 3; ++i) {
            const auto width = Polynomial{{(*half)[i]}} + r;
            for (const auto* endpoint : {&a, &b}) {
                test((*endpoint)[i] - width);
                test((*endpoint)[i] + width);
            }
            const int j = (i + 1) % 3, k = (i + 2) % 3;
            for (double s : {-1., 1.})
                for (double t : {-1., 1.}) {
                    const D middle = (*half)[j] * s * axes[j] + (*half)[k] * t * axes[k];
                    const D side = (*half)[i] * axes[i];
                    pair(a, b, line(middle - side), line(middle + side), rr, test);
                }
        }
    } else {
        pair(a, b, line(n.a + start * n.va, span * n.va), line(n.b + start * n.vb, span * n.vb), rr, test);
    }
    return hit;
}

// Each supporting point moves linearly on the current separating axis.
// A contact needs at least one endpoint pair to close its projected gap.
// Jump directly to the earliest possible time, then find the new axis.
std::optional<Impact3D> advanceMotion(const Motion& moving, const Motion& other, const D* half = nullptr,
                                      const Triangle* face = nullptr) {
    double time = 0;
    for (int k = 0; k < 24; ++k) {
        const D a = moving.a + time * moving.va, b = moving.b + time * moving.vb;
        const D c = other.a + time * other.va, d = other.b + time * other.vb;
        const double radius = moving.r + time * moving.dr, second = other.r + time * other.dr;
        const auto gap = face ? triangleGap(a, b, *face) : half ? boxGap(a, b, *half) : roundGap(a, b, c, d, second);
        const double remaining = gap.separation - radius;
        if (remaining <= tolerance)
            return Impact3D{Vec3(gap.point), Vec3(gap.normal), float(time), float(!k ? std::max(0., -remaining) : 0.)};
        if (time >= 1)
            return {};
        double next = 2;
        const auto check = [&](D delta, D velocity) {
            const double closing = moving.dr + other.dr - glm::dot(velocity, gap.normal);
            if (closing <= 0)
                return;
            const double space = glm::dot(delta, gap.normal) - radius - second;
            next = std::min(next, time + std::max(remaining, space) / closing);
        };
        if (half || face) {
            check(a - gap.point, moving.va);
            check(b - gap.point, moving.vb);
        } else {
            check(a - c, moving.va - other.va);
            check(a - d, moving.va - other.vb);
            check(b - c, moving.vb - other.va);
            check(b - d, moving.vb - other.vb);
        }
        if (next > 1. + 1.e-12 || next <= time)
            return {};
        time = std::min(next, 1.);
    }
    return featureContact(moving, other, half, face, time);
}
} // namespace

bool capsuleEdge(Vec3 a, Vec3 b, float radius, Vec3 x, Vec3 y, SurfaceContact& contact) {
    const auto gap = roundGap(a, b, x, y, 0);
    if (gap.separation >= radius)
        return false;
    const D span = D(y) - D(x);
    const auto t = float(std::clamp(glm::dot(gap.point - D(x), span) / std::max(1.e-24, length2(span)), 0., 1.));
    contact = {{1 - t, t, 0}, -Vec3(gap.normal), radius - float(gap.separation)};
    return true;
}

bool capsuleSurface(Vec3 a, Vec3 b, float radius, Vec3 x, Vec3 y, Vec3 z, SurfaceContact& contact) {
    const D u = D(y) - D(x), v = D(z) - D(x);
    const auto n = glm::cross(u, v);
    const double det = length2(n);
    if (det <= 1.e-24)
        return false;
    const auto gap = triangleGap(a, b, Triangle(x, y, z));
    if (gap.separation >= radius)
        return false;
    const auto q = gap.point - D(x);
    const auto s = glm::dot(glm::cross(q, v), n) / det;
    const auto t = glm::dot(glm::cross(u, q), n) / det;
    const auto w = glm::max(D(1 - s - t, s, t), D(0));
    contact = {Vec3(w / (w.x + w.y + w.z)), -Vec3(gap.normal), radius - float(gap.separation)};
    return true;
}

std::optional<Impact3D> contact3D(const Capsule3D& a0, const Capsule3D& a1, const Capsule3D& b0, const Capsule3D& b1) {
    valid(a0);
    valid(a1);
    valid(b0);
    valid(b1);
    return advanceMotion(Motion(a0, a1), Motion(b0, b1));
}

// Jolt casts a rigid shape with a fixed orientation. Here the two endpoints
// and the radius can each move independently (e.g. a rotating blade). Only
// this non-rigid query needs the polynomial time-of-impact extension.
std::optional<ShapeHit3D> Physics::Space::Item::trace(const Capsule3D& from, const Capsule3D& to) const {
    const D origin(jolt::fromJolt(handle->GetPosition()));
    const auto basis = glm::mat3_cast(glm::normalize(glm::dquat(jolt::fromJolt(handle->GetRotation()))));
    Motion motion(from, to);
    motion.local(glm::transpose(basis), origin);
    std::optional<Impact3D> best;
    int face = -1;
    if (!surface) {
        const bool box = definition.shape == "box";
        const D half = D(definition.size) * .5;
        const D tip(0, definition.shape == "capsule" ? half.y - half.x : 0, 0);
        best = advanceMotion(motion, Motion(-tip, tip, box ? 0 : half.x), box ? &half : nullptr);
    } else {
        // Ask the same Jolt BVH for faces intersecting the swept bounds.
        // Resolve each hit to its original indexed face, including mirrors.
        struct Faces final : JPH::CollideShapeCollector {
            const Surface& surface;
            const Motion& motion;
            std::optional<Impact3D>& best;
            int& face;
            Faces(const Surface& s, const Motion& m, std::optional<Impact3D>& h, int& f)
                : surface(s), motion(m), best(h), face(f) {}
            void AddHit(const JPH::CollideShapeResult& hit) override {
                const int index = surface.triangle(hit.mSubShapeID2);
                const auto& mesh = *surface.geometry->source;
                const auto& f = mesh.faces[index];
                const auto point = [&](uint32_t v) { return D(mesh.vertices[v]) * D(surface.scale); };
                const Triangle triangle(point(f.a), point(f.b), point(f.c));
                const auto contact = advanceMotion(motion, Motion(D(0), D(0), 0), nullptr, &triangle);
                if (contact && (!best || std::tuple{contact->fraction, -contact->depth, index} <
                                             std::tuple{best->fraction, -best->depth, face})) {
                    best = contact;
                    face = index;
                }
            }
        } collector(*surface, motion, best, face);
        const auto a = motion.a, b = motion.b, c = a + motion.va, d = b + motion.vb;
        const auto lo = glm::min(glm::min(a, b), glm::min(c, d)), hi = glm::max(glm::max(a, b), glm::max(c, d));
        const auto pad = std::max(from.radius, to.radius) + .0001f;
        JPH::BoxShape bounds(jolt::toJolt(Vec3((hi - lo) * .5) + pad), 0.f);
        const JPH::TransformedShape target(JPH::Vec3::sZero(), JPH::Quat::sIdentity(), surface->shape, handle->GetID());
        JPH::CollideShapeSettings settings;
        settings.mBackFaceMode = JPH::EBackFaceMode::CollideWithBackFaces;
        settings.mActiveEdgeMode = JPH::EActiveEdgeMode::CollideWithAll;
        const auto transform = JPH::RMat44::sTranslation(jolt::toJolt(Vec3((hi + lo) * .5)));
        target.CollideShape(&bounds, JPH::Vec3::sOne(), transform, settings, JPH::Vec3::sZero(), collector);
    }
    if (!best)
        return {};
    const float length = float(glm::length((motion.va + motion.vb) * .5));
    ShapeHit3D hit{*id,
                   Vec3(origin + basis * D(best->point)),
                   Vec3(basis * D(best->normal)),
                   length * best->fraction,
                   best->depth,
                   definition.sensor,
                   best->fraction,
                   face};
    if (surface) {
        hit.material = surface->geometry->source->material(face);
        hit.surface = surface->sample(face, best->point);
    }
    return hit;
}
} // namespace ifscape
