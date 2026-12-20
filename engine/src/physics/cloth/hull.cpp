#include "hull.hpp"
#include <algorithm>
#include <stdexcept>
namespace ifscape::cloth {
namespace {
// Opposite faces share a dot product. Put the three box directions
// first for the broad phase and keep ties stable at edges.
const auto directions = []() {
    std::array<Vec3, Hull::axes> result{};
    result[0] = {1, 0, 0};
    result[1] = {0, 1, 0};
    result[2] = {0, 0, 1};
    size_t count = 3;
    for (int i = 0; i <= 2; ++i)
        for (int j = -2; j <= 2; ++j)
            for (int k = -2; k <= 2; ++k) {
                if (i == 0 && j <= 0)
                    continue;
                if (std::max({i, std::abs(j), std::abs(k)}) != 2 || (i != 0) + (j != 0) + (k != 0) == 1)
                    continue;
                result.at(count++) = glm::normalize(Vec3(i, j, k));
            }
    return result;
}();
} // namespace
void Hull::begin(const Mat4& joint) {
    pivot = Vec3(joint[3]);
    const auto x = Vec3(joint[0]), z = glm::cross(x, Vec3(joint[1]));
    if (!(glm::dot(x, x) > 1.e-18f && glm::dot(z, z) > 1.e-24f))
        throw std::invalid_argument("singular cloth hull joint");
    const auto right = glm::normalize(x), front = glm::normalize(z);
    rotation = glm::normalize(glm::quat_cast(glm::mat3(right, glm::cross(front, right), front)));
    range.fill(Vec2(1.e30f, -1.e30f));
    samples = 0;
}
void Hull::add(Vec3 local) {
    ++samples;
    for (size_t i = 0; i < axes; ++i) {
        const auto d = glm::dot(directions[i], local);
        range[i].x = std::min(range[i].x, d);
        range[i].y = std::max(range[i].y, d);
    }
}
float Hull::depth(Vec3 at, float thickness) const {
    const Vec3 p = glm::conjugate(rotation) * (at - pivot);
    float distance = 1.e30f;
    for (size_t i = 0; i < axes; ++i) {
        const auto d = glm::dot(directions[i], p);
        distance = std::min(distance, std::min(d - range[i].x, range[i].y - d));
        if (distance < -thickness)
            return 0;
    }
    return distance + thickness;
}

#ifdef IFSCAPE_DEV
// Only a frozen Studio view needs explicit vertices. Intersect a square
// on each support plane with the other half-spaces, in the solver's frame.
Json Hull::vertices(Vec3 origin, float thickness) const {
    using D = glm::dvec3;
    std::array<glm::dvec4, 2 * axes> cuts;
    double span = 0;
    for (size_t i = 0; i < axes; ++i) {
        cuts[2 * i] = glm::dvec4(-directions[i], thickness - range[i].x);
        cuts[2 * i + 1] = glm::dvec4(directions[i], thickness + range[i].y);
        if (i < 3)
            span = std::max(span, std::max(cuts[2 * i].w, cuts[2 * i + 1].w));
    }
    span = std::max(.001, span * 2.);
    std::vector<D> points, face, next;
    for (const auto& edge : cuts) {
        const D n(edge);
        const auto center = n * (edge.w / glm::dot(n, n));
        const auto u = glm::normalize(glm::cross(n, std::abs(n.x) < .8 ? D(1, 0, 0) : D(0, 1, 0))) * span;
        const auto v = glm::cross(n, u);
        face = {center - u - v, center + u - v, center + u + v, center - u + v};
        for (const auto& plane : cuts) {
            if (face.empty())
                break;
            if (&edge == &plane)
                continue;
            next.clear();
            auto a = face.back();
            auto prev = glm::dot(a, D(plane)) - plane.w;
            for (auto b : face) {
                const auto side = glm::dot(b, D(plane)) - plane.w;
                if ((side > 0) != (prev > 0))
                    next.push_back(a + (b - a) * (prev / (prev - side)));
                if (side <= 0)
                    next.push_back(b);
                a = b;
                prev = side;
            }
            face.swap(next);
        }
        for (auto p : face)
            if (std::none_of(points.begin(), points.end(), [&](D q) { return glm::dot(p - q, p - q) < 1.e-14; }))
                points.push_back(p);
    }
    Json result = Json::array();
    for (auto p : points) {
        const auto v = origin + (pivot + rotation * Vec3(p));
        result.push_back({v.x, v.y, v.z});
    }
    return result;
}
#endif

void HullStep::prepare(const Hull& u, const Hull& v, float from, float to, Vec3 delta, float thickness) {
    before = glm::mat3_cast(glm::slerp(u.rotation, v.rotation, from));
    after = glm::mat3_cast(glm::slerp(u.rotation, v.rotation, to));
    pivot0 = glm::mix(u.pivot, v.pivot, from) - delta;
    pivot1 = glm::mix(u.pivot, v.pivot, to);
    for (size_t i = 0; i < Hull::axes; ++i) {
        start[i] = glm::mix(u.range[i], v.range[i], from) + Vec2(-thickness, thickness);
        end[i] = glm::mix(u.range[i], v.range[i], to) + Vec2(-thickness, thickness);
    }
}

float HullStep::clearance(Vec3 at, Vec3 direction, float limit) const {
    const auto p = (at - pivot1) * after;
    const auto v = direction * after;
    float entry = 0, exit = limit;
    for (size_t i = 0; i < Hull::axes; ++i) {
        const auto d = glm::dot(p, directions[i]), s = glm::dot(v, directions[i]);
        const float a = end[i].x - d, b = end[i].y - d;
        if (std::abs(s) < 1.e-8f) {
            if (a >= 0 || b <= 0)
                return limit;
            continue;
        }
        if (s > 0) {
            entry = std::max(entry, a / s);
            exit = std::min(exit, b / s);
        } else {
            entry = std::max(entry, b / s);
            exit = std::min(exit, a / s);
        }
        if (entry >= exit)
            return limit;
    }
    return exit <= 1.e-6f ? limit : entry;
}

bool HullStep::project(Vec3 previous, Vec3 at, bool sweep, Contact& hit) const {
    const auto a = (previous - pivot0) * before, b = (at - pivot1) * after;
    // Clip the segment in the co-rotating frame against the two moving
    // offsets of each slab. For a full pass-through, keep the entering
    // face even when the end point is closer to the opposite face.
    float enter = -1, leave = 1, depth = 1.e30f, correction = 0;
    Vec3 nearest(0), barrier(0);
    for (size_t i = 0; i < Hull::axes; ++i) {
        const Vec3 axis = directions[i];
        const float y = glm::dot(b, axis);
        const float low = y - end[i].x, high = end[i].y - y;
        if (sweep) {
            const float x = glm::dot(a, axis);
            const float l = x - start[i].x, h = start[i].y - x;
            if (l <= 0) {
                if (low <= 0)
                    return false;
                const float t = l / (l - low);
                if (t > enter) {
                    enter = t;
                    barrier = -axis;
                    correction = low;
                }
            } else if (low <= 0)
                leave = std::min(leave, l / (l - low));
            if (h <= 0) {
                if (high <= 0)
                    return false;
                const float t = h / (h - high);
                if (t > enter) {
                    enter = t;
                    barrier = axis;
                    correction = high;
                }
            } else if (high <= 0)
                leave = std::min(leave, h / (h - high));
            if (leave <= enter)
                return false;
        } else if (low <= 0 || high <= 0)
            return false;
        if (low < depth) {
            depth = low;
            nearest = -axis;
        }
        if (high < depth) {
            depth = high;
            nearest = axis;
        }
    }
    if (enter >= 0) {
        nearest = barrier;
        depth = correction;
    }
    if (depth <= 0)
        return false;
    const auto contact = b + nearest * depth;
    hit = {after * nearest, pivot1 - pivot0 + (after - before) * contact, depth};
    return true;
}
} // namespace ifscape::cloth
