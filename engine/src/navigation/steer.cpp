#include "internal.hpp"

namespace ifscape {
namespace {
using namespace navigation;
float segmentDistance(Vec2 point, Vec2 a, Vec2 b) {
    const Vec2 edge = b - a;
    const float len2 = glm::dot(edge, edge);
    const float t = len2 > .000001f ? std::clamp(glm::dot(point - a, edge) / len2, 0.f, 1.f) : 0;
    return glm::distance(point, a + t * edge);
}
struct Candidate {
    float distance;
    const NavNeighbor3D* agent;
};
void addWalls(dtObstacleAvoidanceQuery& avoidance, const dtNavMeshQuery& query, const dtQueryFilter& filter,
              Location here, float range) {
    if (!here.ref)
        return;
    dtPolyRef local[32];
    int count = 0;
    check(query.findLocalNeighbourhood(here.ref, &here.position.x, range, &filter, local, nullptr, &count, 32),
          "surrounding polygons");
    for (int i = 0; i < count && avoidance.getObstacleSegmentCount() < 40; ++i) {
        float segments[6 * 24];
        int n = 0;
        check(query.getPolyWallSegments(local[i], &filter, segments, nullptr, &n, 24), "surrounding edges");
        for (int j = 0; j < n; ++j) {
            const float* a = segments + j * 6;
            const float* b = a + 3;
            if (segmentDistance(flat(here.position), {a[0], a[2]}, {b[0], b[2]}) <= range)
                avoidance.addSegment(a, b);
        }
    }
}
} // namespace

Vec2 Navigation3D::Impl::avoid(const Character3D& actor, Vec2 desired, const NavOptions3D& o,
                               std::span<const NavNeighbor3D> neighbors) const {
    const auto& s = data.settings;
    if (neighbors.empty() || glm::dot(desired, desired) < .000001f)
        return desired;
    const float range = std::max(2 * s.radius, o.speed * o.horizon);
    // Keep the nearest 24 with stable ties, independent of scratch allocation.
    std::array<Candidate, 24> nearby;
    int n = 0;
    for (const auto& other : neighbors) {
        coordinate(other.feet);
        coordinate(other.velocity);
        require(other.radius > 0 && other.radius <= 10 && other.height > 0 && other.height <= 40, "invalid neighbor");
        if (other.feet.y >= actor.feet.y + s.height || actor.feet.y >= other.feet.y + other.height)
            continue;
        const float d = glm::distance(flat(actor.feet), flat(other.feet));
        if (d < .0001f || d > range + s.radius + other.radius)
            continue;
        int i = n;
        while (i && nearby[i - 1].distance > d) {
            if (i < int(nearby.size()))
                nearby[i] = nearby[i - 1];
            --i;
        }
        if (i < int(nearby.size()))
            nearby[i] = {d, &other};
        n = std::min(n + 1, int(nearby.size()));
    }
    if (!n)
        return desired;
    avoidance.reset();
    for (int i = 0; i < n; ++i) {
        const auto& other = *nearby[i].agent;
        const Vec3 pos{other.feet.x, actor.feet.y, other.feet.z};
        avoidance.addCircle(&pos.x, other.radius + .04f, &other.velocity.x, &other.velocity.x);
    }
    const auto here = project(actor.feet);
    addWalls(avoidance, query, filter, here, std::min(12.f, range));
    const Vec3 wish{desired.x * o.speed, 0, desired.y * o.speed};
    const dtObstacleAvoidanceParams options{.4f, 2.f, .55f, .75f, 2.5f, o.horizon, 33, 7, 2, 4};
    Vec3 velocity{0};
    avoidance.sampleVelocityAdaptive(&actor.feet.x, s.radius, o.speed, &actor.velocity.x, &wish.x, &velocity.x,
                                     &options);
    return flat(velocity) / std::max(o.speed, glm::length(flat(velocity)));
}
Json NavStep3D::toJson() const {
    return {{"move", {move.x, move.y}},
            {"target", vector(target)},
            {"status", navStatus(status)},
            {"link", link},
            {"replanned", replanned}};
}

void NavAgent3D::reset() {
    *this = NavAgent3D{};
}

NavStep3D NavAgent3D::steer(const Navigation3D& map, const Character3D& actor, Vec3 goal, const NavOptions3D& o,
                            std::span<const NavNeighbor3D> neighbors) {
    steering(actor.feet, actor.velocity, goal, o);
    require(neighbors.size() <= 4096, "too many local neighbors");
    const auto& s = map.settings();
    const Vec2 at = flat(actor.feet);
    const float drift = glm::distance(goal, goal_);
    bool changed = owner_ != map.impl_.get() || route_.revision != map.revision() || drift >= o.repathDistance ||
                   std::abs(goal.y - goal_.y) > .5f || (age_ >= 24 && drift > .025f) ||
                   std::abs(actor.feet.y - anchor_.y) > std::max(1.f, s.stepHeight * 2);
    if (!changed && next_ < route_.points.size()) {
        const auto a = flat(route_.points[next_ ? next_ - 1 : 0].position);
        const auto b = flat(route_.points[next_].position);
        changed = segmentDistance(at, a, b) > std::max(1.f, 3 * s.radius) ||
                  (next_ + 1 == route_.points.size() && drift > .025f &&
                   glm::distance(at, b) < o.stopDistance + o.repathDistance);
        if (!changed && age_ >= 24 && glm::length(flat(actor.velocity)) < .08f && next_ &&
            route_.points[next_].link.empty() && glm::distance(at, b) > o.stopDistance &&
            !map.map().visible(actor.feet, route_.points[next_].position))
            changed = true;
    } else if (!changed) {
        changed = age_ >= 24 || glm::distance(actor.feet, anchor_) > .1f;
    }
    if (changed) {
        route_ = map.path(actor.feet, goal);
        goal_ = goal;
        owner_ = map.impl_.get();
        next_ = 0;
        age_ = 0;
    }
    anchor_ = actor.feet;
    age_ = std::min(age_ + 1, 24);
    NavStep3D step;
    step.status = route_.status;
    step.replanned = changed;
    step.target = actor.feet;
    const auto& points = route_.points;
    while (next_ < points.size()) {
        const auto& point = points[next_];
        step.target = point.position;
        const Vec2 delta = flat(step.target) - at;
        const float distance = glm::length(delta);
        const bool final = next_ + 1 == points.size();
        const bool crossing = !point.link.empty() && !point.exit;
        const float stop = final && step.status == NavStatus3D::ready ? o.stopDistance : .06f;
        const float tolerance = (final || crossing) ? std::max(.025f, stop) : std::clamp(o.speed / 42.f, .065f, .22f);
        if (distance <= tolerance) {
            if (std::abs(actor.feet.y - step.target.y) > std::max(.65f, s.stepHeight + 2 * s.cellHeight))
                return step;
            if (crossing) {
                step.status = NavStatus3D::link;
                step.link = point.link;
                step.target = points[next_ + 1].position;
                return step;
            }
            if (final) {
                if (step.status == NavStatus3D::ready)
                    step.status = NavStatus3D::arrived;
                return step;
            }
            ++next_;
            continue;
        }
        // Avoidance may carry the character past an exact funnel corner.
        // Keep goals and explicit boarding points strict.
        if (next_ && !final && point.link.empty() && points[next_ + 1].link.empty() &&
            distance <= std::max(1.f, s.radius * 3) && map.map().visible(actor.feet, points[next_ + 1].position)) {
            ++next_;
            continue;
        }
        const Vec2 aim = delta / distance;
        float speed = o.speed;
        if (crossing || final) {
            // Brake ahead of the stop circle. Keep a small inward bias so the
            // discrete character step never settles just outside its target.
            speed = std::min(speed, std::sqrt(36.f * std::max(.005f, distance - stop * .8f)));
        } else {
            const Vec2 out = flat(points[next_ + 1].position - point.position);
            const float turn = std::clamp(glm::dot(aim, out) / std::max(.001f, glm::length(out)), 0.f, 1.f);
            const float through = o.speed * (.32f + .68f * turn);
            speed = std::min(speed, std::sqrt(through * through + 36.f * distance));
        }
        step.move = map.map().avoid(actor, aim * (speed / o.speed), o, neighbors);
        return step;
    }
    return step;
}
} // namespace ifscape
