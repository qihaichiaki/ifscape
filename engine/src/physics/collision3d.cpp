#include <ifscape/collision3d.hpp>
#include "space.hpp"
#include "particle_contacts.hpp"
#include <Jolt/Physics/Collision/ShapeCast.h>
#include <Jolt/Physics/Collision/Shape/CapsuleShape.h>
#include <Jolt/Physics/Collision/Shape/SphereShape.h>
#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <tuple>

namespace ifscape {
namespace {
using jolt::fromJolt;
using jolt::toJolt;
bool finite(Vec3 v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}
void valid(const Capsule3D& shape) {
    if (!finite(shape.a) || !finite(shape.b) || !(shape.radius > 0 && std::isfinite(shape.radius)))
        throw std::invalid_argument("trace needs finite coordinates and positive radius");
}
bool earlier(const ShapeHit3D& a, const ShapeHit3D& b) {
    return std::tie(a.fraction, a.distance, a.id) < std::tie(b.fraction, b.distance, b.id);
}

// Probe and particle batches reuse the scene BVH. They run against a
// synchronized pose between game hooks, never while bodies are being edited.
template <class Visit> void candidates(const JPH::PhysicsSystem& system, Vec3 low, Vec3 high, Visit&& visit) {
    struct Collector final : JPH::CollideShapeBodyCollector {
        const JPH::BodyLockInterfaceNoLock& bodies;
        Visit& visit;
        Collector(const JPH::BodyLockInterfaceNoLock& b, Visit& v) : bodies(b), visit(v) {}
        void AddHit(const JPH::BodyID& id) override { visit(*bodies.TryGetBody(id)); }
    } collector(system.GetBodyLockInterfaceNoLock(), visit);
    system.GetBroadPhaseQuery().CollideAABox({toJolt(low), toJolt(high)}, collector);
}

struct Witness : Impact3D {
    int face = -1;
    float approach{};
};
} // namespace

struct Physics::Space::Sweep final : JPH::CastShapeCollector, JPH::CollideShapeCollector {
    const Item* current{};
    std::optional<Witness> best;
    std::optional<ShapeHit3D> first;
    std::vector<ShapeHit3D>* all;
    const bool sliding;
    JPH::SphereShape sphere;
    std::optional<JPH::CapsuleShape> capsule;
    JPH::RMat44 pose;
    JPH::Vec3 direction, halfSpan;
    float length;

    Sweep(const Capsule3D& c, Vec3 delta, bool slide, std::vector<ShapeHit3D>* hits = nullptr)
        : all(hits), sliding(slide), sphere(c.radius), direction(toJolt(delta)), length(glm::length(delta)) {
        const auto span = toJolt(c.b - c.a);
        halfSpan = span * .5f;
        const float height = span.Length();
        if (height > 1.e-7f) {
            capsule.emplace(.5f * height, c.radius);
            const auto rotation = JPH::Quat::sFromTo(JPH::Vec3::sAxisY(), span / height);
            pose = JPH::RMat44::sRotationTranslation(rotation, toJolt(.5f * (c.a + c.b)));
        } else
            pose = JPH::RMat44::sTranslation(toJolt(c.a));
    }

    void select(ShapeHit3D hit) {
        if (all)
            all->push_back(std::move(hit));
        else if (!first || earlier(hit, *first)) {
            first = std::move(hit);
            // Equal distances must still be visited to resolve entity ID ties.
            const auto bound = std::nextafter(first->fraction, 2.f);
            if (first->fraction > 0 && bound < JPH::CastShapeCollector::GetEarlyOutFraction())
                JPH::CastShapeCollector::UpdateEarlyOutFraction(bound);
        }
    }
    void OnBody(const JPH::Body& body) override {
        current = &Item::get(body);
        best.reset();
    }
    void OnBodyEnd() override {
        if (!best)
            return;
        const auto& h = *best;
        ShapeHit3D hit{*current->id, h.point, h.normal, length * h.fraction, h.depth, current->definition.sensor,
                       h.fraction,   h.face};
        if (current->surface) {
            hit.material = current->surface->geometry->source->material(h.face);
            const auto point = current->handle->GetInverseCenterOfMassTransform() * toJolt(h.point);
            hit.surface = current->surface->sample(h.face, fromJolt(point));
        }
        select(std::move(hit));
    }
    // Reduce all mesh manifolds to one stable hit per body. Use input
    // face IDs rather than relying on the native tree traversal order.
    void consider(const JPH::CollideShapeResult& hit, float t) {
        const auto& item = *current;
        const bool slide = sliding && !item.definition.sensor;
        if (t > 1 || hit.mPenetrationAxis.IsNearZero(1.e-12f))
            return;
        const auto n = -hit.mPenetrationAxis.Normalized();
        const float approach = -direction.Dot(n);
        // Project the witnesses onto the separation axis. Using
        // their total distance turns tangential round-off on large
        // floors into an apparent penetration at flush contact.
        const float separation = (hit.mContactPointOn1 - hit.mContactPointOn2).Dot(n);
        if (t == 0 && separation > 1.e-5f)
            return;
        const float depth = t == 0 ? std::max(0.f, -separation) : 0.f;
        if (slide && length > 0 && depth <= 1.e-5f && approach <= 1.e-5f * length)
            return;
        const auto point = pose.GetTranslation() + hit.mContactPointOn2;
        if (item.surface && slide && length > 0 && depth <= 1.e-5f) {
            // GJK may report a grazing edge while crossing between
            // coplanar triangles. Reject only if the entire capsule
            // starts outside this face plane and cannot approach it.
            const auto plane = item.handle->GetWorldSpaceSurfaceNormal(hit.mSubShapeID2, point);
            const float h = -hit.mContactPointOn2.Dot(plane);
            const float reach = sphere.GetRadius() + std::abs(halfSpan.Dot(plane));
            const float travel = direction.Dot(plane) * (h < 0 ? -1.f : 1.f);
            if (std::abs(h) >= reach - 1.e-5f && travel >= -1.e-6f * length)
                return;
        }
        const int face = item.surface ? item.surface->triangle(hit.mSubShapeID2) : -1;
        if (best && std::tuple{best->fraction, -best->depth, -best->approach, best->face} <=
                        std::tuple{t, -depth, -approach, face})
            return;
        best = Witness{{fromJolt(point), fromJolt(n), t, depth}, face, approach};
    }
    void AddHit(const JPH::ShapeCastResult& hit) override { consider(hit, hit.mFraction); }
    void AddHit(const JPH::CollideShapeResult& hit) override { consider(hit, 0); }

    template <class Target, class... Filters> void test(const Target& target, const Filters&... filters) {
        const JPH::Shape* shape = capsule ? static_cast<const JPH::Shape*>(&*capsule) : &sphere;
        if (length > 0) {
            JPH::ShapeCastSettings settings;
            settings.SetBackFaceMode(JPH::EBackFaceMode::CollideWithBackFaces);
            settings.mUseShrunkenShapeAndConvexRadius = true;
            settings.mReturnDeepestPoint = true;
            settings.mActiveEdgeMovementDirection = direction;
            settings.mCollisionTolerance = 1.e-6f;
            settings.mPenetrationTolerance = 1.e-6f;
            const JPH::RShapeCast cast(shape, JPH::Vec3::sOne(), pose, direction);
            target.CastShape(cast, settings, pose.GetTranslation(), *this, filters...);
        } else {
            JPH::CollideShapeSettings settings;
            settings.mBackFaceMode = JPH::EBackFaceMode::CollideWithBackFaces;
            settings.mMaxSeparationDistance = 1.e-5f;
            settings.mCollisionTolerance = 1.e-6f;
            settings.mPenetrationTolerance = 1.e-6f;
            target.CollideShape(shape, JPH::Vec3::sOne(), pose, settings, pose.GetTranslation(), *this, filters...);
        }
    }
};

struct ParticleContacts::Item {
    const Physics::Space::Item* object;
    JPH::TransformedShape target;
    Vec3 low, high;
    explicit Item(const Physics::Space::Item& body) : object(&body), target(body.handle->GetTransformedShape()) {
        const auto& bounds = body.handle->GetWorldSpaceBounds();
        low = fromJolt(bounds.mMin);
        high = fromJolt(bounds.mMax);
    }
};
ParticleContacts::ParticleContacts(Collision3D world, uint16_t mask, std::string_view owner, std::string_view parent)
    : physics_(world.physics_), mask_(mask), owner_(owner), parent_(parent) {
}
ParticleContacts::~ParticleContacts() = default;
void ParticleContacts::gather(Vec3 low, Vec3 high) {
    low_ = glm::min(low_, low - .55f);
    high_ = glm::max(high_, high + .55f);
    items_.clear();
    const auto* space = physics_.space_.get();
    if (!space || space->items.empty())
        return;
    candidates(space->system, low_, high_, [&](const JPH::Body& body) {
        const auto& item = Physics::Space::Item::get(body);
        if ((item.definition.category & mask_) && !body.IsSensor() && *item.id != owner_ && *item.id != parent_)
            items_.emplace_back(item);
    });
    std::sort(items_.begin(), items_.end(), [](const auto& a, const auto& b) { return *a.object->id < *b.object->id; });
}
std::span<const ParticleContacts::Contact> ParticleContacts::query(Vec3 previous, Vec3 at, float radius) {
    hits_.clear();
    if (!finite(previous) || !finite(at) || !std::isfinite(radius))
        throw std::invalid_argument("non-finite particle sweep");
    radius = std::max(radius, 1.e-5f);
    const auto low = glm::min(previous, at) - radius - 1.e-5f, high = glm::max(previous, at) + radius + 1.e-5f;
    if (glm::any(glm::lessThan(low, low_)) || glm::any(glm::greaterThan(high, high_)))
        gather(low, high);
    if (items_.empty())
        return {};
    const Vec3 delta = at - previous;
    Physics::Space::Sweep probe(Capsule3D::sphere(previous, radius), delta, true);
    for (const auto& candidate : items_) {
        if (glm::any(glm::lessThan(high, candidate.low)) || glm::any(glm::greaterThan(low, candidate.high)))
            continue;
        probe.OnBody(*candidate.object->handle);
        probe.test(candidate.target);
        const auto& hit = probe.best;
        if (!hit)
            continue;
        const float depth = hit->depth + (1 - hit->fraction) * hit->approach;
        if (!(depth > 1.e-7f))
            continue;
        const auto velocity = candidate.object->handle->GetPointVelocity(toJolt(hit->point));
        hits_.push_back({*candidate.object->id, hit->normal, fromJolt(velocity), depth});
    }
    return hits_;
}

Capsule3D Capsule3D::standing(Vec3 feet, float radius, float height) {
    if (!(radius > 0 && height >= 2 * radius && std::isfinite(height)))
        throw std::invalid_argument("standing capsule needs positive radius and height >= diameter");
    return {feet + Vec3(0, radius, 0), feet + Vec3(0, height - radius, 0), radius};
}
std::optional<ShapeHit3D> Collision3D::collect(const Capsule3D& shape, Vec3 delta, Filter3D filter,
                                               std::vector<ShapeHit3D>* hits, std::string_view skip,
                                               const Capsule3D* end) const {
    valid(shape);
    if (end)
        valid(*end);
    const Vec3 extent(std::max(shape.radius, end ? end->radius : 0.f) + 1.e-5f);
    const Vec3 a = glm::min(shape.a, shape.b), b = glm::max(shape.a, shape.b);
    const Vec3 lo = glm::min(a, end ? glm::min(end->a, end->b) : a + delta) - extent;
    const Vec3 hi = glm::max(b, end ? glm::max(end->a, end->b) : b + delta) + extent;
    if (!(finite(delta) && finite(lo) && finite(hi) && std::isfinite(glm::length(hi - lo))))
        throw std::invalid_argument("cast needs finite coordinates, displacement and positive radius");
    const auto* space = physics_.space_.get();
    if (!space || space->items.empty() || !filter.mask || (filter.mode == QueryMode::sensors && !space->sensorCount))
        return {};
    const bool deforming = end && (end->radius != shape.radius || end->a - shape.a != end->b - shape.b);
    const Physics::Space::QueryFilter select(filter, skip);
    Physics::Space::Sweep sweep(shape, end ? end->a - shape.a : delta, !end, hits);
    if (deforming) {
        candidates(space->system, lo, hi, [&](const JPH::Body& body) {
            if (select.ShouldCollide(body.GetObjectLayer()) && select.ShouldCollideLocked(body))
                if (auto hit = Physics::Space::Item::get(body).trace(shape, *end))
                    sweep.select(std::move(*hit));
        });
    } else {
        sweep.test(space->system.GetNarrowPhaseQuery(), JPH::BroadPhaseLayerFilter{}, select, select);
    }
    if (hits)
        std::sort(hits->begin(), hits->end(), earlier);
    return sweep.first;
}
std::optional<ShapeHit3D> Collision3D::sweep(const Capsule3D& shape, Vec3 delta, Filter3D filter) const {
    return collect(shape, delta, filter, nullptr);
}
std::vector<ShapeHit3D> Collision3D::sweepAll(const Capsule3D& shape, Vec3 delta, Filter3D filter) const {
    std::vector<ShapeHit3D> hits;
    collect(shape, delta, filter, &hits);
    return hits;
}
std::optional<ShapeHit3D> Collision3D::trace(const Capsule3D& from, const Capsule3D& to, Filter3D filter) const {
    return collect(from, Vec3(0), filter, nullptr, {}, &to);
}
std::vector<ShapeHit3D> Collision3D::traceAll(const Capsule3D& from, const Capsule3D& to, Filter3D filter) const {
    std::vector<ShapeHit3D> hits;
    collect(from, Vec3(0), filter, &hits, {}, &to);
    return hits;
}
std::optional<Collision3D::Support> Collision3D::support(const std::string& id) const {
    const auto* space = physics_.space_.get();
    if (!space)
        return {};
    const auto it = space->items.find(id);
    if (it == space->items.end() || it->second.definition.sensor)
        return {};
    const auto& body = *it->second.handle;
    return Support{fromJolt(body.GetPosition()), glm::mat3_cast(fromJolt(body.GetRotation())), it->second.instance};
}
} // namespace ifscape
