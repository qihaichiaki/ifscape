#include "solver.hpp"
#include "physics/particle_contacts.hpp"
#include <glm/gtc/quaternion.hpp>
#include <algorithm>
#include <cmath>
#include <limits>
#include <queue>
#include <stdexcept>

namespace ifscape {
namespace {
void verify(bool value, const char* why) {
    if (!value)
        throw std::invalid_argument(std::string("cloth: ") + why);
}
bool finite3(Vec3 v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}
constexpr std::array<std::string_view, 6> sides{"left", "right", "bottom", "top", "back", "front"};
} // namespace
void Cloth3D::validate() const {
    verify(std::find(sides.begin(), sides.end(), pin) != sides.end(), "unknown pin edge");
    verify(follow >= 0 && follow <= 1, "follow must be in [0,1]");
    verify(band >= 0 && band < 1, "pin band must be in [0,1)");
    verify(density >= .005f && density <= 100 && stretch >= 0 && stretch <= 1 && bend >= 0 && bend <= 1e7f,
           "density, stretch or bend out of range");
    verify(strainLimit >= 0 && strainLimit <= 1, "strainLimit must be in [0,1]");
    verify(damping >= 0 && damping <= 100 && drag >= 0 && drag <= 50 && std::abs(gravity) <= 10, "invalid forces");
    verify(windScale >= 0 && windScale <= 100 && gust >= 0 && gust <= 2 && glm::length(wind) <= 200, "invalid wind");
    verify(substeps >= 1 && substeps <= 16 && iterations >= 1 && iterations <= 16 && iterations * substeps <= 64,
           "expected 1..16 substeps and iterations, product <=64");
    verify(teleport > 0 && teleport <= 10000 && friction >= 0 && friction <= 1 && thickness >= 0 && thickness <= 1 &&
               (!floor || std::isfinite(*floor)),
           "invalid teleport, friction, thickness or floor");
    verify(capsules.size() <= 32, "expected at most 32 capsules");
    for (const auto& c : capsules)
        verify(finite3(c.a) && finite3(c.b) && c.radius > 0 && c.radius <= 100, "invalid collision capsule");
    verify(hulls.size() <= 16, "expected at most 16 hulls");
    for (const auto& group : hulls) {
        verify(!group.empty() && group.size() <= 16, "expected 1..16 joints per hull");
        for (auto it = group.begin(); it != group.end(); ++it)
            verify(!it->empty() && it->size() <= 4096 && it->find('\0') == std::string::npos &&
                       std::find(group.begin(), it, *it) == it,
                   "invalid or duplicate hull joint");
    }
}
namespace cloth {
namespace {
float square(Vec3 v) {
    return glm::dot(v, v);
}
Vec3 unit(Vec3 n) {
    return n / std::sqrt(std::max(square(n), 1.e-24f));
}
Json xyz(Vec3 v) {
    return {v.x, v.y, v.z};
}
constexpr float pi = 3.14159265359f;
// Signed rotation about the common edge, invariant to the order in which
// the two incident faces appeared in the glTF document.
float dihedral(Vec3 e, Vec3 n1, Vec3 n2) {
    return std::atan2(glm::dot(e, glm::cross(n1, n2)), glm::dot(n1, n2));
}
} // namespace
void Solver::reset(const Cloth3D& input, ParticleContacts* world) {
    const auto& basis = frame_.basis;
    ++resets_;
    fixed_ = contacts_ = 0;
    mass_ = 0;
    points.clear();
    edges_.clear();
    tethers_.clear();
    hinges_.clear();
    verify(rest.size() >= 3 && rest.size() <= 16384 && !faces.empty() && faces.size() <= 32768,
           "expected 3..16384 welded points and 1..32768 triangles");
    const int side = int(std::find(sides.begin(), sides.end(), input.pin) - sides.begin());
    const int axis = side / 2;
    float lo = rest.front()[axis], hi = lo;
    for (const auto& p : rest) {
        lo = std::min(lo, p[axis]);
        hi = std::max(hi, p[axis]);
        const Vec3 at = basis * p;
        points.push_back({at, at, Vec3(0), Vec3(0), Vec3(0), 0});
    }
    verify(hi - lo > 1.e-6f, "pin axis has zero extent");
    std::map<std::pair<uint32_t, uint32_t>, uint32_t> adjacent;
    for (const auto& tri : faces) {
        const Vec3 a = points[tri[0]].at, b = points[tri[1]].at, c = points[tri[2]].at;
        const float mass = input.density * glm::length(glm::cross(b - a, c - a)) * .5f;
        verify(mass > 1.e-12f && std::isfinite(mass), "degenerate triangle");
        mass_ += mass;
        for (uint32_t i = 0; i < 3; ++i) {
            const auto x = tri[i], y = tri[(i + 1) % 3], other = tri[(i + 2) % 3];
            points[x].inverseMass += mass / 3;
            const auto u = std::min(x, y), v = std::max(x, y);
            const Vec3 p = points[u].at;
            const Vec3 e = points[v].at - p;
            auto [it, first] = adjacent.emplace(std::make_pair(u, v), other);
            if (first) {
                edges_.push_back({u, v, glm::length(e), 0});
            } else {
                const uint32_t far = it->second;
                verify(far != UINT32_MAX && far != other, "overlapping or non-manifold triangles");
                const Vec3 n1 = glm::cross(e, points[far].at - p), n2 = glm::cross(points[other].at - p, e);
                hinges_.push_back({u, v, far, other, dihedral(unit(e), n1, n2)});
                it->second = UINT32_MAX;
            }
        }
    }
    for (size_t i = 0; i < points.size(); ++i) {
        auto& point = points[i];
        verify(point.inverseMass > 0, "unreferenced vertex");
        const float dist = side % 2 ? hi - rest[i][axis] : rest[i][axis] - lo;
        const bool pinned = dist <= (hi - lo) * input.band;
        point.inverseMass = pinned ? 0 : 1 / point.inverseMass;
        fixed_ += pinned;
    }
    verify(fixed_ < points.size(), "pin band includes every point");
    deriveTethers();
    // Project initial overlaps without imparting a large impact velocity
    // to a garment that has just spawned or travelled through a portal.
    collide(input, frame_, frame_, 0, 1, 0, world);
    if (contacts_) {
        for (int pass = 0; pass < 12; ++pass) {
            for (auto& p : points)
                p.last = p.at;
            solve(input, 1.f / (60 * input.substeps));
            contacts_ = 0;
            collide(input, frame_, frame_, 0, 1, 0, world);
        }
    }
    if (world)
        measureWorld(input, *world, frame_.origin);
    normals();
}
// An inextensible path to the nearest pin places an upper bound on the
// straight-line distance. Long pieces retain their weight with few iterations.
void Solver::deriveTethers() {
    using Link = std::pair<float, uint32_t>;
    std::priority_queue<Link, std::vector<Link>, std::greater<Link>> pending;
    std::vector<std::vector<Link>> links(points.size());
    std::vector<float> cost(points.size(), std::numeric_limits<float>::infinity());
    std::vector<uint32_t> source(points.size());
    for (const auto& e : edges_) {
        links[e.a].emplace_back(e.length, e.b);
        links[e.b].emplace_back(e.length, e.a);
    }
    for (uint32_t i = 0; i < points.size(); ++i)
        if (!points[i].inverseMass) {
            source[i] = i;
            pending.emplace(cost[i] = 0, i);
        }
    while (!pending.empty()) {
        auto [d, u] = pending.top();
        pending.pop();
        if (d != cost[u])
            continue;
        for (auto [len, v] : links[u])
            if (d + len < cost[v]) {
                source[v] = source[u];
                pending.emplace(cost[v] = d + len, v);
            }
    }
    for (uint32_t i = 0; i < points.size(); ++i) {
        verify(std::isfinite(cost[i]), "every connected piece needs at least one pin");
        if (cost[i])
            tethers_.push_back({source[i], i, cost[i] * 1.003f, 0});
    }
}
void Solver::normals() {
    for (auto& p : points)
        p.normal = Vec3(0);
    for (const auto& f : faces) {
        auto& a = points[f[0]];
        auto& b = points[f[1]];
        auto& c = points[f[2]];
        const Vec3 n = glm::cross(b.at - a.at, c.at - a.at);
        a.normal += n;
        b.normal += n;
        c.normal += n;
    }
    for (auto& p : points)
        p.normal = unit(p.normal);
}
void Solver::integrate(const Cloth3D& s, const glm::mat3& pins, Vec3 wind, float time, float h) {
    const float decay = std::exp(-s.damping * h);
    const float drag = .5f * 1.225f * s.drag * h / s.density;
    // Integrate quadratic pressure analytically along the current normal, so
    // a large gust cannot reverse the relative velocity within one step.
    for (size_t i = 0; i < points.size(); ++i) {
        auto& p = points[i];
        p.last = p.at;
        if (!p.inverseMass) {
            p.at = pins * rest[i];
            continue;
        }
        p.v.y -= 9.80665f * s.gravity * h;
        const float phase = time * 3.13f + glm::dot(p.at, Vec3(2.31f, 1.7f, 1.1f));
        const float gust = 1 + s.gust * (.65f * std::sin(phase) + .35f * std::sin(phase * 1.67f - time * 2.1f));
        const float u = glm::dot(wind * gust - (p.v + p.carried), p.normal);
        const float k = drag * std::abs(u);
        p.v += p.normal * (u * (k / (1 + k)));
        p.at += p.v * (h * decay);
    }
}
void Solver::solve(const Cloth3D& s, float h) {
    const float stretch = s.stretch / (h * h), bend = s.bend / (h * h);
    for (auto& e : edges_)
        e.lambda = 0;
    // One compliant hinge projection per small step. Extra iterations
    // target the much stiffer in-plane stretch constraints.
    for (const auto& f : hinges_) {
        auto& a = points[f.a];
        auto& b = points[f.b];
        auto& p = points[f.p];
        auto& q = points[f.q];
        const Vec3 e = b.at - a.at, ap = p.at - a.at, aq = q.at - a.at;
        const Vec3 n1 = glm::cross(e, ap), n2 = glm::cross(aq, e);
        const float len2 = square(e), l1 = square(n1), l2 = square(n2);
        if (len2 < 1.e-14f || std::min(l1, l2) < 1.e-20f)
            continue;
        const float len = std::sqrt(len2);
        float error = dihedral(e / len, n1, n2) - f.angle;
        if (error > pi)
            error -= 2 * pi;
        if (error < -pi)
            error += 2 * pi;
        const Vec3 gp = n1 * (-len / l1), gq = n2 * (-len / l2);
        const Vec3 gb = -(gp * glm::dot(ap, e) + gq * glm::dot(aq, e)) / len2;
        const Vec3 ga = -gp - gq - gb;
        const float w = a.inverseMass * square(ga) + b.inverseMass * square(gb) + p.inverseMass * square(gp) +
                        q.inverseMass * square(gq);
        if (w <= 0)
            continue;
        const float change = -error / (w + bend);
        a.at += ga * (change * a.inverseMass);
        b.at += gb * (change * b.inverseMass);
        p.at += gp * (change * p.inverseMass);
        q.at += gq * (change * q.inverseMass);
    }
    for (int it = 0; it < s.iterations; ++it) {
        for (const auto& t : tethers_) {
            auto& x = points[t.b].at;
            const Vec3 a = points[t.a].at;
            const Vec3 delta = x - a;
            const float q = square(delta);
            if (q > t.length * t.length)
                x = a + delta * (t.length / std::sqrt(q));
        }
        for (size_t i = 0; i < edges_.size(); ++i) {
            auto& c = edges_[it % 2 ? edges_.size() - 1 - i : i];
            auto& a = points[c.a];
            auto& b = points[c.b];
            const float w = a.inverseMass + b.inverseMass;
            if (w == 0)
                continue;
            const Vec3 diff = a.at - b.at;
            const float l = glm::length(diff);
            if (l < 1.e-9f)
                continue;
            const float change = (c.length - l - stretch * c.lambda) / (w + stretch);
            c.lambda += change;
            const Vec3 dx = diff * (change / l);
            a.at += dx * a.inverseMass;
            b.at -= dx * b.inverseMass;
        }
    }
}
void Solver::collide(const Cloth3D& s, const Anchor& start, const Anchor& end, float from, float to, float h,
                     ParticleContacts* world) {
    if (!s.floor && end.obstacles.empty() && end.hulls.empty() && !world) {
        if (s.strainLimit > 0)
            limitStrain(s.strainLimit);
        return;
    }
    if (from == 0)
        worldContacts_ = 0;
    const Vec3 origin = glm::mix(start.origin, end.origin, to);
    const Vec3 delta = (end.origin - start.origin) * (to - from);
    const float floor = s.floor ? *s.floor + s.thickness - glm::mix(start.origin.y, end.origin.y, to)
                                : -std::numeric_limits<float>::infinity();
    struct Segment {
        Vec3 a, e, stepA, stepB;
        float inv, radius, reach;
    };
    std::array<Segment, 32> segments;
    std::array<HullStep, 16> hulls;
    for (size_t i = 0; i < end.hulls.size(); ++i)
        hulls[i].prepare(start.hulls[i], end.hulls[i], from, to, delta, s.thickness);
    size_t count = 0;
    for (size_t i = 0; i < end.obstacles.size(); ++i) {
        const auto& u = start.obstacles[i];
        const auto& v = end.obstacles[i];
        auto& g = segments[count++];
        g.a = glm::mix(u.a, v.a, to);
        g.e = glm::mix(u.b, v.b, to) - g.a;
        g.inv = 1 / std::max(square(g.e), 1.e-16f);
        g.stepA = delta + (v.a - u.a) * (to - from);
        g.stepB = delta + (v.b - u.b) * (to - from);
        g.radius = v.radius + s.thickness;
        g.reach = std::max(0.f, g.radius * .5f - std::sqrt(std::max(square(g.stepA), square(g.stepB))));
    }
    for (auto& p : points) {
        if (p.inverseMass == 0)
            continue;
        const Vec3 previous = p.last - p.carried * h;
        const Vec3 unconstrained = p.at;
        // A second collider can push a particle back into the first. Iterate
        // only the affected points, applying tangential friction just once.
        for (int pass = 0; pass < 8; ++pass) {
            bool active = false;
            const auto project = [&](Vec3 n, float depth, Vec3 ride) {
                ++contacts_;
                active |= depth > 1.e-6f;
                p.at += n * depth;
                if (pass != 0)
                    return;
                const Vec3 step = p.at - previous - ride;
                const Vec3 tangent = step - n * glm::dot(step, n);
                p.at -= tangent * std::min(1.f, s.friction * depth / (1.e-8f + glm::length(tangent)));
            };
            for (size_t i = 0; i < count; ++i) {
                const auto& g = segments[i];
                const float t = std::clamp(glm::dot(p.at - g.a, g.e) * g.inv, 0.f, 1.f);
                const Vec3 d = p.at - (g.a + g.e * t);
                const float d2 = square(d);
                const bool fast = pass == 0 && h > 0 && square(p.at - previous) >= g.reach * g.reach;
                if (d2 >= g.radius * g.radius && !fast)
                    continue;
                const Vec3 ride = glm::mix(g.stepA, g.stepB, t);
                if (fast) {
                    // Sweep against the material point on the moving segment.
                    // Exact for a translating sphere, local approximation for
                    // a rotating capsule. Reject trajectories moving away.
                    const Vec3 step = p.at - previous - ride;
                    const Vec3 last = d - step;
                    const float approach = glm::dot(step, last);
                    const float speed = square(step);
                    const float gap = square(last) - g.radius * g.radius;
                    const float disc = approach * approach - speed * gap;
                    if (approach < 0 && disc >= 0 && gap >= -1.e-7f && speed > 1.e-12f) {
                        const float hit = std::max(0.f, (-approach - std::sqrt(disc)) / speed);
                        if (hit < 1) {
                            const auto n = unit(last + step * hit);
                            project(n, std::max(0.f, g.radius - glm::dot(n, d)), ride);
                            continue;
                        }
                    }
                }
                if (d2 >= g.radius * g.radius)
                    continue;
                const float len = std::sqrt(d2);
                const Vec3 n = len < 1.e-8f
                                   ? (std::abs(g.e.y) < .999f * glm::length(g.e) ? unit(glm::cross(g.e, Vec3(0, 1, 0)))
                                                                                 : Vec3(0, 0, 1))
                                   : d / len;
                project(n, g.radius - len, ride);
            }
            for (size_t i = 0; i < end.hulls.size(); ++i) {
                HullStep::Contact contact;
                if (hulls[i].project(previous, p.at, pass == 0 && h > 0, contact))
                    project(contact.normal, contact.depth, contact.ride);
            }
            if (!active || count + end.hulls.size() < 2)
                break;
        }
        // When the wearer presses cloth against a wall, two incompatible
        // projections can eject a point sideways. In that case keep the
        // structural solution tangentially and enforce the wall plane.
        const auto displace = [&](Vec3 normal, float penetration, Vec3 ride) {
            const Vec3 motion = p.at - previous - ride;
            const auto tangent = motion - normal * glm::dot(normal, motion);
            const Vec3 offset = normal * penetration -
                                tangent * std::min(1.f, s.friction * penetration / (1.e-8f + glm::length(tangent)));
            const float len = glm::length(offset);
            if (len < 1.e-9f)
                return;
            const auto dir = offset / len;
            float limit = len;
            for (size_t i = 0; i < count && limit > 0; ++i) {
                const auto& g = segments[i];
                const auto t = std::clamp(glm::dot(p.at - g.a, g.e) * g.inv, 0.f, 1.f);
                const Vec3 d = p.at - (g.a + g.e * t);
                const float approach = -glm::dot(d, dir);
                if (approach <= 0)
                    continue;
                const float distance = glm::length(d);
                limit = std::min(limit, std::max(0.f, distance * (distance - g.radius) / approach));
            }
            for (size_t i = 0; i < end.hulls.size() && limit > 0; ++i)
                limit = hulls[i].clearance(p.at, dir, limit);
            if (limit + 1.e-6f < len) {
                const auto shift = unconstrained - p.at;
                p.at = unconstrained + normal * (penetration - glm::dot(shift, normal));
                const auto slide = p.at - previous - ride;
                const auto drift = slide - normal * glm::dot(slide, normal);
                p.at -= drift * std::min(1.f, s.friction * penetration / (1.e-8f + glm::length(drift)));
            } else
                p.at += offset;
            ++contacts_;
        };
        if (p.at.y < floor)
            displace(Vec3(0, 1, 0), floor - p.at.y, Vec3(0));
        if (world) {
            const Vec3 before = p.at;
            for (const auto& hit : world->query(origin + (h > 0 ? previous : p.at), origin + p.at, s.thickness)) {
                const float needed = hit.depth - glm::dot(p.at - before, hit.normal);
                if (!(needed > 1.e-7f))
                    continue;
                displace(hit.normal, needed, hit.velocity * h);
                ++worldContacts_;
            }
        }
    }
    if (s.strainLimit > 0)
        limitStrain(s.strainLimit);
}
// Alternating traversal avoids a persistent bias toward the first edge.
// Bound work even when hard pins make the requested limit infeasible.
void Solver::limitStrain(float strain) {
    for (int k = 0; k < 6; ++k) {
        bool active = false;
        for (size_t i = 0; i < edges_.size(); ++i) {
            const auto& edge = edges_[k % 2 ? edges_.size() - 1 - i : i];
            auto& a = points[edge.a];
            auto& b = points[edge.b];
            const auto delta = a.at - b.at;
            const float maxLen = edge.length * (1 + strain);
            const float q = square(delta);
            if (q <= maxLen * maxLen)
                continue;
            const float w = a.inverseMass + b.inverseMass;
            if (w <= 0)
                continue;
            active = true;
            const auto correction = delta * ((1 - maxLen / std::sqrt(q)) / w);
            a.at -= a.inverseMass * correction;
            b.at += b.inverseMass * correction;
        }
        if (!active)
            break;
    }
}
// Recheck only the final pose. Other contacts and the strain pass can
// shift the same point again after the original projection.
void Solver::measureWorld(const Cloth3D& spec, ParticleContacts& world, Vec3 origin) {
    blockedPin_ = {};
    blockedFree_ = {};
    for (uint32_t index = 0; index < points.size(); ++index) {
        const auto& p = points[index];
        auto& worst = p.inverseMass == 0 ? blockedPin_ : blockedFree_;
        const Vec3 position = origin + p.at;
        for (const auto& hit : world.query(position, position, spec.thickness))
            if (hit.depth > worst.depth)
                worst = {hit.depth, index, std::string(hit.body)};
    }
}
void Solver::move(const Cloth3D& s, Anchor target, Vec2 flow, float time, float dt, ParticleContacts* world) {
    verify(std::abs(glm::determinant(target.basis)) > 1.e-10f, "singular transform");
    const auto metric = glm::transpose(target.basis) * target.basis;
    const auto oldMetric = glm::transpose(frame_.basis) * frame_.basis;
    bool resized = false;
    for (int i = 0; i < 3; ++i)
        resized |= square(metric[i] - oldMetric[i]) > 1.e-8f * std::max(square(oldMetric[i]), 1.e-12f);
    const Vec3 travel = target.origin - frame_.origin;
    if (points.empty() || resized || target.hulls.size() != frame_.hulls.size() ||
        target.obstacles.size() != frame_.obstacles.size() || square(travel) >= s.teleport * s.teleport ||
        glm::determinant(target.basis) * glm::determinant(frame_.basis) < 0) {
        frame_ = std::move(target);
        reset(s, world);
        return;
    }
    if (!(dt > 0)) {
        if (frame_.basis != target.basis) {
            const auto delta = target.basis * glm::inverse(frame_.basis);
            for (auto& p : points) {
                p.at = delta * p.at;
                p.v = delta * p.v;
            }
            normals();
        }
        frame_ = std::move(target);
        if (world)
            measureWorld(s, *world, frame_.origin);
        return;
    }
    contacts_ = 0;
    const float h = dt / s.substeps;
    const Vec3 wind = s.wind + Vec3(flow.x, 0, flow.y) * s.windScale;
    const Vec3 shift = travel / float(s.substeps);
    // Preserve the shape of the pinned edge on rapid turns. Linear matrix
    // interpolation would shrink it to a point on a 180 degree turn.
    const glm::quat identity(1, 0, 0, 0);
    const auto rotation = glm::normalize(glm::quat_cast(target.basis * glm::inverse(frame_.basis)));
    const auto ride = glm::mat3_cast(glm::slerp(identity, rotation, s.follow / s.substeps));
    for (int k = 0; k < s.substeps; ++k) {
        const float a = float(k) / s.substeps, b = float(k + 1) / s.substeps;
        for (auto& p : points) {
            if (s.follow > 0) {
                const Vec3 turned = ride * p.at;
                p.carried = (turned - p.at + shift * s.follow) / h;
                p.at = turned - shift * (1 - s.follow);
                p.v = ride * p.v;
            } else
                p.at -= shift;
        }
        const auto pins =
            k + 1 == s.substeps ? target.basis : glm::mat3_cast(glm::slerp(identity, rotation, b)) * frame_.basis;
        integrate(s, pins, wind, time - dt * (1 - b), h);
        solve(s, h);
        collide(s, frame_, target, a, b, h, world);
        for (auto& p : points) {
            p.v = (p.at - p.last) / h;
            verify(finite3(p.v), "non-finite velocity");
        }
        normals();
    }
    frame_ = std::move(target);
    if (world)
        measureWorld(s, *world, frame_.origin);
}
Json Solver::inspect(std::optional<size_t> index) const {
    if (index) {
        verify(*index < points.size(), "point index out of range (zero based)");
        const auto& p = points[*index];
        return {{"index", *index},
                {"rest", xyz(rest[*index])},
                {"position", xyz(frame_.origin + p.at)},
                {"velocity", xyz(p.v + p.carried)},
                {"normal", xyz(p.normal)},
                {"fixed", p.inverseMass == 0}};
    }
    float peak = 0, stretch = 0;
    uint32_t a = 0, b = 0;
    for (const auto& p : points)
        peak = std::max(peak, square(p.v + p.carried));
    for (const auto& e : edges_) {
        const float tension = glm::length(points[e.a].at - points[e.b].at) / e.length - 1;
        if (stretch < tension) {
            a = e.a;
            b = e.b;
            stretch = tension;
        }
    }
    return {{"points", points.size()},
            {"triangles", faces.size()},
            {"pins", fixed_},
            {"edges", edges_.size()},
            {"hinges", hinges_.size()},
            {"mass", mass_},
            {"resets", resets_ - 1},
            {"contacts", contacts_},
            {"peakSpeed", std::sqrt(peak)},
            {"stretch", stretch},
            {"edgeCenter", xyz(frame_.origin + (points[a].at + points[b].at) * .5f)},
            {"edgePoints", {xyz(frame_.origin + points[a].at), xyz(frame_.origin + points[b].at)}},
            {"edge", {a, b}}};
}
void Solver::contacts(Json& result, const Cloth3D& s) const {
    struct Hit {
        float depth{};
        uint32_t point{};
        int collider{};
    };
    Hit pinned, free;
    for (uint32_t i = 0; i < points.size(); ++i) {
        const auto& p = points[i];
        auto& hit = p.inverseMass == 0 ? pinned : free;
        const auto accept = [&](float depth, int index) {
            if (depth > hit.depth)
                hit = {depth, i, index};
        };
        if (s.floor)
            accept(*s.floor + s.thickness - (p.at.y + frame_.origin.y), -1);
        for (size_t j = 0; j < frame_.obstacles.size(); ++j) {
            const auto& o = frame_.obstacles[j];
            const Vec3 e = o.b - o.a;
            const float t = std::clamp(glm::dot(p.at - o.a, e) / std::max(square(e), 1.e-16f), 0.f, 1.f);
            accept(o.radius + s.thickness - glm::length(p.at - (o.a + e * t)), int(j));
        }
        for (size_t j = 0; j < frame_.hulls.size(); ++j)
            accept(frame_.hulls[j].depth(p.at, s.thickness), -2 - int(j));
    }
    const auto emit = [&](const char* label, Hit h) {
        if (h.depth > 1.e-6f)
            result[label] = {{"depth", h.depth},
                             {"point", h.point},
                             {h.collider < -1 ? "hull" : "capsule", h.collider < -1 ? -2 - h.collider : h.collider},
                             {"position", xyz(frame_.origin + points[h.point].at)}};
    };
    emit("pinOverlap", pinned);
    emit("overlap", free);
    if (s.worldMask) {
        result["worldContacts"] = worldContacts_;
        const auto report = [&](const char* label, const Blocked& hit, float current) {
            if (hit.depth > std::max(1.e-6f, current))
                result[label] = {{"point", hit.point},
                                 {"depth", hit.depth},
                                 {"body", hit.body},
                                 {"position", xyz(frame_.origin + points[hit.point].at)}};
        };
        report("pinOverlap", blockedPin_, pinned.depth);
        report("overlap", blockedFree_, free.depth);
    }
    for (const auto& hull : frame_.hulls)
        result["hullSamples"].push_back(hull.samples);
}
} // namespace cloth
} // namespace ifscape
