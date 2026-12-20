#include "internal.hpp"
#include <functional>

namespace ifscape {
namespace {
using namespace navigation;
struct Intent {
    Vec2 feet, aim, speed, bias{};
    float mobility{};
    bool waiting{};
};
struct Passage {
    Vec2 center, axis;
    float depth, level, weight;
};
// Tile edges split even a straight doorway. Combine adjacent observations before choosing who yields.
void addPassage(std::vector<Passage>& gates, Passage g, float radius) {
    for (auto& gate : gates) {
        const Vec2 delta = g.center - gate.center;
        const float reach = gate.depth + g.depth + radius;
        if (std::abs(gate.level - g.level) > radius || glm::length(delta) > reach ||
            std::abs(glm::dot(delta, Vec2(-gate.axis.y, gate.axis.x))) > 1.2f * radius)
            continue;
        if (glm::dot(gate.axis, g.axis) < 0)
            g.axis = -g.axis;
        const Vec2 direction = glm::normalize(gate.axis * gate.weight + g.axis * g.weight);
        const float along = glm::dot(direction, delta);
        const float low = std::min(-gate.depth, along - g.depth), high = std::max(gate.depth, along + g.depth);
        gate.center +=
            direction * ((low + high) * .5f) + (delta - along * direction) * (g.weight / (g.weight + gate.weight));
        gate.axis = direction;
        gate.depth = (high - low) * .5f;
        gate.weight += g.weight;
        return;
    }
    if (gates.size() < 256)
        gates.push_back(g);
}
// The baked floor is already eroded by one radius on each side. An opposing
// edge closer than one more diameter leaves room for only one line of feet.
void gather(std::vector<Passage>& gates, const auto& map, std::vector<dtPolyRef>& refs, float span) {
    std::sort(refs.begin(), refs.end());
    refs.erase(std::unique(refs.begin(), refs.end()), refs.end());
    for (auto ref : refs) {
        float edges[6 * 24];
        int count = 0;
        if (dtStatusFailed(map.query.getPolyWallSegments(ref, &map.filter, edges, nullptr, &count, 24)))
            continue;
        for (int i = 0; i < count; ++i) {
            const float* edge = edges + i * 6;
            Vec2 a{edge[0], edge[2]}, b{edge[3], edge[5]};
            const float length = glm::distance(a, b);
            if (length < span * .20f)
                continue;
            const Vec2 axis = (b - a) / length, inward{axis.y, -axis.x}, center = (a + b) * .5f;
            const Vec3 from{center.x, (edge[1] + edge[4]) * .5f, center.y};
            const Vec3 to = from + span * Vec3(inward.x, 0, inward.y);
            dtRaycastHit hit{};
            if (dtStatusFailed(map.query.raycast(ref, &from.x, &to.x, &map.filter, 0, &hit)) || hit.t >= 1 ||
                hit.t <= .01f)
                continue;
            const Vec2 opposite{hit.hitNormal[0], hit.hitNormal[2]};
            if (glm::dot(inward, opposite) > -.65f)
                continue;
            const Vec2 across = glm::normalize(inward - opposite);
            const Vec2 tangent{-across.y, across.x};
            addPassage(gates, {center + inward * (span * .5f * hit.t), tangent, length * .5f, from.y, length},
                       map.data.settings.radius);
        }
    }
}
struct Boundary {
    size_t i;
    Vec2 axis;
    float closing;
};
struct PairLimit {
    size_t a, b;
    Vec2 axis;
    float closing, share;
};
void limit(Vec2& v, float speed) {
    if (glm::dot(v, v) > speed * speed)
        v *= speed / glm::length(v);
}
void guide(Intent& actor, Vec2 delta) {
    if (glm::dot(delta, delta) > glm::dot(actor.bias, actor.bias))
        actor.bias = delta;
}
} // namespace
std::vector<NavStep3D> NavAgent3D::steerGroup(const Navigation3D& nav, std::span<const NavRequest3D> requests) {
    const auto& s = nav.settings();
    const size_t count = requests.size();
    require(count <= 256, "too many agents");
    std::array<NavAgent3D*, 256> ids{};
    for (size_t i = 0; i < count; ++i) {
        const auto& r = requests[i];
        require(r.agent != nullptr, "missing group navigator");
        steering(r.feet, r.velocity, r.goal, r.options);
        ids[i] = r.agent;
    }
    std::sort(ids.begin(), ids.begin() + count, std::less<NavAgent3D*>{});
    require(std::adjacent_find(ids.begin(), ids.begin() + count) == ids.begin() + count,
            "duplicate navigator in group");
    std::vector<NavStep3D> steps;
    steps.reserve(count);
    std::vector<Intent> crowd;
    crowd.reserve(count);
    Character3D actor;
    for (const auto& r : requests) {
        actor.feet = r.feet;
        actor.velocity = r.velocity;
        auto& step = steps.emplace_back(r.agent->steer(nav, actor, r.goal, r.options));
        const Vec2 wish = step.move * r.options.speed;
        crowd.push_back({flat(r.feet), wish, wish, {}, step.move != Vec2{} ? 1.f : 0.f});
    }
    if (count < 2) {
        if (count)
            requests.front().agent->queued_ = 0;
        return steps;
    }
    const auto& map = nav.map();
    std::vector<Boundary> walls;
    walls.reserve(count);
    std::vector<dtPolyRef> refs;
    const float diameter = s.radius * 2 + std::min(.06f, s.radius * .2f);
    for (size_t i = 0; i < count; ++i) {
        if (crowd[i].mobility == 0)
            continue;
        const auto& r = requests[i];
        const auto here = map.project(r.feet);
        if (!here.ref)
            continue;
        dtPolyRef local[32];
        int n = 0;
        if (dtStatusSucceed(map.query.findLocalNeighbourhood(here.ref, &here.position.x, diameter * 3, &map.filter,
                                                             local, nullptr, &n, 32)))
            refs.insert(refs.end(), local, local + n);
        Vec2 delta = crowd[i].feet - flat(here.position);
        float d = glm::length(delta);
        const float pad = std::min(.02f, s.radius * .06f);
        if (d > .00001f) {
            walls.push_back({i, delta / d, -(d + pad) * 8});
            continue;
        }
        const float reach = std::min(2.f, r.options.speed * .16f);
        Vec3 hit{}, normal{};
        if (dtStatusFailed(
                map.query.findDistanceToWall(here.ref, &here.position.x, reach, &map.filter, &d, &hit.x, &normal.x)) ||
            d >= reach)
            continue;
        delta = flat(hit) - crowd[i].feet;
        d = glm::length(delta);
        if (d > .00001f)
            walls.push_back({i, delta / d, (d - pad) * 8});
    }
    std::vector<Passage> gates;
    gather(gates, map, refs, diameter);
    for (const auto& gate : gates) {
        const Vec2 right{-gate.axis.y, gate.axis.x};
        struct Crossing {
            size_t i;
            float sign, priority, lateral, distance;
            bool inside;
            bool blocked{};
        };
        std::vector<Crossing> flow;
        for (size_t i = 0; i < count; ++i) {
            const auto& req = requests[i];
            auto& a = crowd[i];
            if (steps[i].status != NavStatus3D::ready || !req.agent->route_.points[req.agent->next_].link.empty())
                continue;
            if (a.waiting || a.mobility == 0 || std::abs(gate.level - req.feet.y) > s.stepHeight + 2 * s.cellHeight)
                continue;
            const Vec2 delta = a.feet - gate.center;
            const float z = glm::dot(delta, gate.axis);
            const float x = glm::dot(delta, right);
            if (std::abs(z) > gate.depth + 5 * diameter || std::abs(x) > 4 * diameter)
                continue;
            const float end = glm::dot(flat(req.goal) - gate.center, gate.axis);
            const float sign = end > 0 ? 1.f : -1.f;
            const float advance = z * sign;
            if (std::abs(end) < gate.depth || advance > gate.depth + 1.15f * diameter)
                continue;
            const bool inside = std::abs(x) < (advance > 0 ? 1.f : .6f) * diameter &&
                                std::abs(z) < gate.depth + (advance > 0 ? 2.f : 1.35f) * diameter;
            if (!inside && advance > 0)
                continue;
            const bool recent = req.agent->queued_ && glm::distance(req.agent->passage_, gate.center) < diameter;
            if (advance > 0 && !recent)
                continue;
            if (!inside && !recent && glm::length(flat(steps[i].target) - gate.center) > gate.depth + 1.4f * diameter)
                continue;
            const float approach = std::max(0.f, -advance - gate.depth);
            const float wait = recent ? float(req.agent->queued_) : 0.f;
            const float priority = inside ? -advance
                                          : std::sqrt(x * x + approach * approach) - .012f * wait -
                                                .65f * std::min(std::abs(end), 16.f * diameter);
            flow.push_back({i, sign, priority, x, advance, inside});
        }
        if (flow.size() < 2)
            continue;
        // Let the front row enter before people stuck behind it. Waiting
        // time and distance beyond the exit break ties in a dense formation.
        for (auto& f : flow) {
            if (f.inside)
                continue;
            const Vec2 target = gate.center - gate.axis * (f.sign * gate.depth);
            const Vec2 line = target - crowd[f.i].feet;
            const float length2 = glm::dot(line, line);
            if (length2 < diameter * diameter)
                continue;
            for (const auto& other : flow) {
                if (f.sign != other.sign || f.i == other.i)
                    continue;
                const Vec2 v = crowd[other.i].feet - crowd[f.i].feet;
                const float t = glm::dot(v, line) / length2;
                if (t > .0f && t < 1.f && glm::length(v - t * line) < .9f * diameter &&
                    glm::length(line - v) + .2f * diameter < std::sqrt(length2)) {
                    f.blocked = true;
                    break;
                }
            }
        }
        std::sort(flow.begin(), flow.end(), [](const auto& a, const auto& b) {
            if (a.inside != b.inside)
                return a.inside;
            if (a.blocked != b.blocked)
                return !a.blocked;
            return a.priority == b.priority ? a.i < b.i : a.priority < b.priority;
        });
        const float sign = flow.front().sign;
        int position = 0;
        for (auto& f : flow) {
            auto& a = crowd[f.i];
            const float speed = requests[f.i].options.speed;
            const Vec2 forward = gate.axis * f.sign;
            const float entry = gate.depth + 1.f * diameter;
            Vec2 target = gate.center;
            if (f.sign != sign) {
                // Leave space for the other stream to emerge and turn.
                target += right * (std::abs(f.lateral) > .35f * diameter ? std::copysign(1.f, f.lateral) : f.sign) *
                          std::max(2.6f * diameter, std::abs(f.lateral));
                target -= forward * std::max(entry + 1.25f * diameter, -f.distance);
            } else {
                const int slot = position++;
                const int leading = flow.front().distance > -gate.depth ? 2 : 1;
                if (slot >= leading && f.distance < -gate.depth) {
                    const float back = entry + diameter * (.35f + .60f * std::min(slot - leading, 2));
                    target -= forward * back;
                    target += right * (f.lateral * .4f);
                } else if (f.distance < -entry && std::abs(f.lateral) > .35f * diameter)
                    target -= forward * entry;
                else if (f.distance < -.35f * diameter)
                    target += forward * (f.distance + .85f * diameter);
                else
                    target += forward * (gate.depth + 1.75f * diameter);
            }
            if (f.distance < gate.depth + .75f * diameter)
                a.speed = (target - a.feet) * 4.f;
            limit(a.speed, speed);
            a.aim = a.speed;
            auto& navAgent = *requests[f.i].agent;
            if (glm::distance(navAgent.passage_, gate.center) > diameter)
                navAgent.queued_ = 0;
            navAgent.passage_ = gate.center;
            navAgent.queued_ = std::min(navAgent.queued_ + 1, 600);
            a.waiting = true;
        }
    }
    for (size_t i = 0; i < count; ++i)
        if (!crowd[i].waiting)
            requests[i].agent->queued_ = 0;

    // Anticipate crossings from both preferred velocities. The following
    // pair constraints bound closing speed along the current separation axis.
    std::vector<PairLimit> contacts;
    contacts.reserve(4 * count);
    for (size_t i = 0; i < count; ++i)
        for (size_t j = i + 1; j < count; ++j) {
            Intent& a = crowd[i];
            Intent& b = crowd[j];
            const auto& ra = requests[i];
            const auto& rb = requests[j];
            if (a.mobility + b.mobility == 0 || std::abs(ra.feet.y - rb.feet.y) >= s.height)
                continue;
            const Vec2 delta = b.feet - a.feet;
            const float d2 = glm::dot(delta, delta);
            const float range =
                diameter + std::max(ra.options.speed * ra.options.horizon, rb.options.speed * rb.options.horizon);
            if (d2 > range * range)
                continue;
            const float d = std::sqrt(d2);
            const Vec2 axis = d > .0001f ? delta / d : Vec2(1, 0);
            float share = a.mobility / (a.mobility + b.mobility);
            if (share == .5f) {
                const float leader = glm::dot(axis, a.aim / ra.options.speed + b.aim / rb.options.speed);
                share = leader > .20f ? .94f : leader < -.2f ? .06f : .28f;
            }
            const float gap = d - diameter;
            const float closing = gap * 5;
            if (closing < ra.options.speed + rb.options.speed)
                contacts.push_back({i, j, axis, closing, share});
            if (a.waiting && b.waiting)
                continue;
            const Vec2 rel = a.aim - b.aim;
            const float rel2 = glm::dot(rel, rel);
            if (rel2 < .01f)
                continue;
            const float t = glm::dot(delta, rel) / rel2;
            if (t <= 0 || t > std::max(ra.options.horizon, rb.options.horizon))
                continue;
            const Vec2 right = Vec2(-rel.y, rel.x) / std::sqrt(rel2);
            const float offset = glm::dot(delta, right);
            const float miss = diameter + .05f - std::abs(offset);
            if (miss <= 0)
                continue;
            const Vec2 bias = right * ((offset > 0.15f ? -1.f : 1.f) * miss / std::max(.22f, t));
            guide(a, bias * share);
            guide(b, -bias * (1 - share));
        }
    for (size_t i = 0; i < count; ++i) {
        auto& a = crowd[i];
        const float speed = requests[i].options.speed;
        limit(a.bias, .55f * speed);
        a.speed += a.bias;
        limit(a.speed, speed);
        if (a.mobility > 0) {
            Vec2 change = a.speed - flat(requests[i].velocity);
            limit(change, .65f);
            a.speed = flat(requests[i].velocity) + change;
            limit(a.speed, speed);
        }
    }
    // Keep the requested velocity change within the standard grounded
    // controller's 0.75 m/s per tick. Early iterations favor the leader,
    // then share residual error between the mobile participants.
    for (int pass = 0; pass < 24; ++pass) {
        float residual = 0;
        for (auto& wall : walls) {
            auto& a = crowd[wall.i];
            const float diff = glm::dot(a.speed, wall.axis) - wall.closing;
            if (diff > 0) {
                residual = std::max(residual, diff);
                a.speed -= diff * wall.axis;
            }
        }
        for (auto& pair : contacts) {
            auto& a = crowd[pair.a];
            auto& b = crowd[pair.b];
            float diff = glm::dot(a.speed - b.speed, pair.axis) - pair.closing;
            if (diff <= 0)
                continue;
            residual = std::max(residual, diff);
            const Vec2 shift = pair.axis * diff;
            const float share = pass < 10 ? pair.share : a.mobility / (a.mobility + b.mobility);
            a.speed -= share * shift;
            b.speed += (1 - share) * shift;
        }
        if (residual < .0001f)
            break;
        for (size_t i = 0; i < count; ++i) {
            auto& a = crowd[i];
            if (a.mobility == 0)
                continue;
            const Vec2 origin = flat(requests[i].velocity);
            Vec2 delta = a.speed - origin;
            limit(delta, .72f);
            a.speed = origin + delta;
            limit(a.speed, requests[i].options.speed);
        }
    }
    for (size_t i = 0; i < count; ++i) {
        auto& a = crowd[i];
        steps[i].move = a.speed / std::max(requests[i].options.speed, glm::length(a.speed));
    }
    return steps;
}
} // namespace ifscape
