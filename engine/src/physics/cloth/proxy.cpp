#include "proxy.hpp"
#include <algorithm>
#include <cmath>
#include <numeric>
#include <stdexcept>

namespace ifscape::cloth {
namespace {
float square(Vec3 v) {
    return glm::dot(v, v);
}
struct Nearest {
    float distance = std::numeric_limits<float>::infinity();
    uint32_t face = UINT32_MAX;
    Vec3 weights{0};
};
// Closest point in a triangle's Voronoi regions, returned in barycentrics.
Vec3 project(Vec3 x, Vec3 a, Vec3 b, Vec3 c) {
    const Vec3 u = b - a, v = c - a, p = x - a, q = x - b, r = x - c;
    const float ax = glm::dot(u, p), ay = glm::dot(v, p);
    if (ax <= 0 && ay <= 0)
        return {1, 0, 0};
    const float bx = glm::dot(u, q), by = glm::dot(v, q);
    if (bx >= 0 && by <= bx)
        return {0, 1, 0};
    const float wc = ax * by - bx * ay;
    if (wc <= 0 && ax >= 0 && bx <= 0) {
        const float t = ax / (ax - bx);
        return {1 - t, t, 0};
    }
    const float cx = glm::dot(u, r), cy = glm::dot(v, r);
    if (cy >= 0 && cx <= cy)
        return {0, 0, 1};
    const float wb = cx * ay - ax * cy;
    if (wb <= 0 && ay >= 0 && cy <= 0) {
        const float t = ay / (ay - cy);
        return {1 - t, 0, t};
    }
    const float wa = bx * cy - cx * by;
    if (wa <= 0 && by >= bx && cx >= cy) {
        const float t = (by - bx) / ((by - bx) + (cx - cy));
        return {0, 1 - t, t};
    }
    const float scale = 1 / (wa + wb + wc);
    return Vec3(wa, wb, wc) * scale;
}
Vec3 apply(const Solver& s, const Face& f, Vec3 w) {
    return s.rest[f[0]] * w.x + s.rest[f[1]] * w.y + s.rest[f[2]] * w.z;
}
struct Tree {
    struct Node {
        Vec3 lo{1.e30f}, hi{-1.e30f};
        uint32_t first, count, left, right;
        float bound(Vec3 p) const { return square(glm::clamp(p, lo, hi) - p); }
    };
    const Solver& s;
    std::vector<Node> nodes;
    std::vector<uint32_t> order;
    explicit Tree(const Solver& solver) : s(solver), order(s.faces.size()) {
        std::iota(order.begin(), order.end(), 0u);
        split(0, uint32_t(order.size()));
    }
    uint32_t split(uint32_t start, uint32_t count) {
        const auto index = uint32_t(nodes.size());
        nodes.emplace_back();
        Node n{};
        for (uint32_t k = start; k < start + count; ++k)
            for (uint32_t i : s.faces[order[k]]) {
                n.lo = glm::min(n.lo, s.rest[i]);
                n.hi = glm::max(n.hi, s.rest[i]);
            }
        if (count <= 6) {
            n.first = start;
            n.count = count;
        } else {
            const Vec3 d = n.hi - n.lo;
            int axis = d.x > d.y ? 0 : 1;
            if (d.z > d[axis])
                axis = 2;
            auto centroid = [&](uint32_t idx) {
                const auto& f = s.faces[idx];
                return s.rest[f[0]][axis] + s.rest[f[1]][axis] + s.rest[f[2]][axis];
            };
            auto begin = order.begin() + start;
            std::nth_element(begin, begin + count / 2, begin + count,
                             [&](uint32_t a, uint32_t b) { return centroid(a) < centroid(b); });
            n.left = split(start, count / 2);
            n.right = split(start + count / 2, count - count / 2);
        }
        nodes[index] = n;
        return index;
    }
    void visit(Vec3 p, Nearest& hit, uint32_t index = 0) const {
        const auto& n = nodes[index];
        if (n.count) {
            for (uint32_t k = n.first; k < n.first + n.count; ++k) {
                const auto id = order[k];
                const auto& f = s.faces[id];
                const Vec3 w = project(p, s.rest[f[0]], s.rest[f[1]], s.rest[f[2]]);
                const float d = square(apply(s, f, w) - p);
                if (d < hit.distance || (d == hit.distance && id < hit.face))
                    hit = {d, id, w};
            }
            return;
        }
        auto a = n.left, b = n.right;
        if (nodes[a].bound(p) > nodes[b].bound(p))
            std::swap(a, b);
        if (nodes[a].bound(p) <= hit.distance)
            visit(p, hit, a);
        if (nodes[b].bound(p) <= hit.distance)
            visit(p, hit, b);
    }
};
glm::mat3 basis(Vec3 n, Vec3 edge, glm::mat3 fallback) {
    const Vec3 lateral = glm::cross(n, edge);
    if (square(n) < 1.e-18f || square(lateral) < 1.e-20f)
        return fallback;
    const Vec3 x = glm::normalize(lateral), z = glm::normalize(n);
    return glm::mat3(x, glm::cross(z, x), z);
}
} // namespace
void Proxy::bind(const Solver& s, std::span<const Vec3> visual) {
    if (s.rest.size() > 16384 || s.faces.size() > 32768 || s.faces.empty())
        throw std::invalid_argument("cloth proxy requires 1..32768 triangles and at most 16384 points");
    joints_.resize(s.rest.size());
    std::vector<Vec3> normals(s.rest.size(), Vec3(0));
    std::vector<float> lengths(s.rest.size());
    for (const auto& f : s.faces) {
        const Vec3 n = glm::cross(s.rest[f[1]] - s.rest[f[0]], s.rest[f[2]] - s.rest[f[0]]);
        if (square(n) < 1.e-20f)
            throw std::invalid_argument("degenerate cloth proxy");
        for (int j = 0; j < 3; ++j) {
            const auto id = f[j], adj = f[(j + 1) % 3];
            normals[id] += n;
            const float d = square(s.rest[id] - s.rest[adj]);
            if (d > lengths[id]) {
                lengths[id] = d;
                joints_[id].neighbor = adj;
            }
        }
    }
    for (size_t i = 0; i < s.rest.size(); ++i) {
        auto& joint = joints_[i];
        if (lengths[i] == 0 || square(normals[i]) < 1.e-20f)
            throw std::invalid_argument("unused vertex or inconsistent winding on cloth proxy");
        joint.inverse = glm::transpose(basis(normals[i], s.rest[joint.neighbor] - s.rest[i], glm::mat3(1)));
        joint.rotation = glm::mat3(1);
    }
    const Tree tree(s);
    links_.reserve(visual.size());
    posed.resize(visual.size());
    for (const Vec3 v : visual) {
        Nearest best;
        tree.visit(v, best);
        if (best.face == UINT32_MAX)
            throw std::invalid_argument("failed to bind visual vertex to cloth proxy");
        const auto& f = s.faces[best.face];
        links_.push_back({f, best.weights, v, v - apply(s, f, best.weights)});
        gap = std::max(gap, std::sqrt(best.distance));
    }
}
void Proxy::deform(const Solver& s) {
    const auto basisToWorld = s.frame().basis;
    const auto toLocal = glm::inverse(basisToWorld);
    const auto toNormal = glm::transpose(basisToWorld) * (glm::determinant(basisToWorld) < 0 ? -1.f : 1.f);
    for (size_t i = 0; i < joints_.size(); ++i)
        joints_[i].current = toLocal * s.points[i].at;
    for (size_t i = 0; i < joints_.size(); ++i) {
        auto& j = joints_[i];
        const auto edge = joints_[j.neighbor].current - j.current;
        j.rotation = basis(toNormal * s.points[i].normal, edge, j.rotation * glm::transpose(j.inverse)) * j.inverse;
    }
    for (size_t i = 0; i < links_.size(); ++i) {
        auto& out = posed[i];
        const auto& b = links_[i];
        out.rotation = glm::mat3(0);
        out.at = Vec3(0);
        for (int k = 0; k < 3; ++k) {
            const auto id = b.ids[k];
            const auto& j = joints_[id];
            // Use the proxy exactly at simulation vertices. Within each
            // triangle soften the planar facets with the three tangent frames.
            const Vec3 residual = glm::mix(b.offset, b.query - s.rest[id], .58f);
            out.at += (j.current + j.rotation * residual) * b.weights[k];
            out.rotation += j.rotation * b.weights[k];
        }
    }
}
} // namespace ifscape::cloth
