#include "skin_shape.hpp"
#include "jolt.hpp"
#include <Jolt/AABBTree/AABBTreeBuilder.h>
#include <Jolt/Geometry/ClosestPoint.h>
#include <Jolt/Geometry/RayAABox.h>
#include <Jolt/Geometry/RayTriangle.h>
#include <Jolt/TriangleSplitter/TriangleSplitterBinning.h>
#include <stdexcept>
#include <algorithm>
#ifdef _MSC_VER
#include <execution>
#endif

namespace ifscape::articulation {
using jolt::fromJolt;
using jolt::toJolt;

SkinShape::SkinShape(std::span<const Vec3> rest, std::span<const Face> faces) : vertices(rest.size()) {
    jolt::initialize();
    JPH::VertexList v;
    JPH::IndexedTriangleList f;
    if (rest.empty() || faces.empty())
        throw std::invalid_argument("skin support needs triangles");
    for (const auto& p : rest)
        v.emplace_back(p.x, p.y, p.z);
    for (auto [a, b, c] : faces) {
        if (a >= vertices || b >= vertices || c >= vertices || a == b || b == c || a == c)
            throw std::invalid_argument("skin support triangle index");
        f.emplace_back(a, b, c);
    }
    JPH::TriangleSplitterBinning split(v, f);
    JPH::AABBTreeBuilder tree(split, 4);
    JPH::AABBTreeBuilderStats stats;
    const auto* root = tree.Build(stats);
    for (const auto& tri : tree.GetTriangles())
        triangles.push_back({tri.mIdx[0], tri.mIdx[1], tri.mIdx[2]});
    // Flatten in depth-first order, with an escape index for misses.
    nodes.reserve(tree.GetNodes().size());
    const auto copy = [&](auto&& self, const JPH::AABBTreeBuilder::Node* src) -> void {
        auto& n = nodes.emplace_back();
        if (src->HasChildren()) {
            self(self, src->GetChild(0, tree.GetNodes()));
            n.right = unsigned(nodes.size());
            self(self, src->GetChild(1, tree.GetNodes()));
        } else {
            n.first = src->mTrianglesBegin;
            n.count = src->GetTriangleCount();
        }
        n.skip = unsigned(nodes.size());
    };
    copy(copy, root);
}

void SkinShape::refit(std::span<const Vec3> points, std::vector<Bounds>& bounds) const {
    if (points.size() != vertices)
        throw std::invalid_argument("skin support vertex count");
    // Keep the entire tree in Jolt SIMD bounds. A moving sheet is
    // refitted again on each contact pass, including internal nodes.
    bounds.resize(nodes.size());
    for (size_t i = nodes.size(); i-- > 0;) {
        const auto& n = nodes[i];
        if (!n.count) {
            const auto& a = bounds[i + 1];
            const auto& b = bounds[n.right];
            bounds[i] = a;
            bounds[i].Encapsulate(b);
        } else {
            JPH::AABox box;
            for (auto j = n.first; j < n.first + n.count; ++j)
                for (auto index : triangles[j])
                    box.Encapsulate(toJolt(points[index]));
            bounds[i] = box;
        }
    }
}

void SkinShape::contacts(std::span<const Vec3> points, std::span<const Bounds> bounds, std::span<const Vec3> probes,
                         std::vector<Hit>& hits, float radius, float thickness, std::optional<Vec3> inside,
                         bool reverse) const {
    hits.resize(probes.size());
    const auto query = [&](Vec3 point) {
        return inside ? project(points, bounds, point, radius, thickness, *inside, reverse)
                      : contact(points, bounds, point, radius, thickness);
    };
#ifdef _MSC_VER
    // The Windows STL parallel backend uses the system worker pool.
    // Only independent queries run in parallel. Reduce hits in material
    // order so task scheduling cannot change momentum or tie-breaking.
    if (probes.size() >= 256) {
        std::transform(std::execution::par, probes.begin(), probes.end(), hits.begin(), query);
        return;
    }
#endif
    std::transform(probes.begin(), probes.end(), hits.begin(), query);
}

// For two nested sheets the Euclidean closest face may change sides
// after a fold. Find the outer envelope of the inner sheet along a
// local outward ray, keeping its actual barycentric coordinates.
SkinShape::Hit SkinShape::project(std::span<const Vec3> points, std::span<const Bounds> bounds, Vec3 point,
                                  float radius, float thickness, Vec3 inside, bool reverse) const {
    const auto d = toJolt(point - inside);
    if (d.LengthSq() < 1.e-12f)
        return {};
    const auto axis = (reverse ? -d : d).Normalized();
    const auto p = toJolt(point) + thickness * axis;
    const auto ray = -axis;
    const JPH::RayInvDirection inv(ray);
    const Face* face = nullptr;
    float best = radius + thickness;
    for (unsigned i = 0; i < nodes.size();) {
        const auto& n = nodes[i];
        const auto& b = bounds[i];
        if (JPH::RayAABox(p, inv, b.mMin, b.mMax) >= best) {
            i = n.skip;
            continue;
        }
        for (auto j = n.first; j < n.first + n.count; ++j) {
            const auto& tri = triangles[j];
            const float t =
                JPH::RayTriangle(p, ray, toJolt(points[tri[0]]), toJolt(points[tri[1]]), toJolt(points[tri[2]]));
            if (t < best) {
                best = t;
                face = &tri;
            }
        }
        ++i;
    }
    if (!face)
        return {};
    const auto [ia, ib, ic] = *face;
    const auto at = p + ray * best;
    float u, v, w;
    if (!JPH::ClosestPoint::GetBaryCentricCoordinates(toJolt(points[ia]) - at, toJolt(points[ib]) - at,
                                                      toJolt(points[ic]) - at, u, v, w))
        return {};
    const auto weights = glm::max(Vec3(u, v, w), Vec3(0));
    return {*face, fromJolt(axis), weights / (weights.x + weights.y + weights.z), radius + thickness - best};
}

SkinShape::Hit SkinShape::contact(std::span<const Vec3> points, std::span<const Bounds> bounds, Vec3 point,
                                  float radius, float thickness) const {
    JPH_ASSERT(points.size() == vertices && bounds.size() == nodes.size());
    const auto p = toJolt(point);
    float best = std::max(radius * radius, thickness * thickness);
    auto nearest = JPH::Vec3::sZero();
    const Face* face = nullptr;
    unsigned feature = 0;
    for (unsigned i = 0; i < nodes.size();) {
        const auto& n = nodes[i];
        const auto& b = bounds[i];
        if (b.GetSqDistanceTo(p) >= best) {
            i = n.skip;
            continue;
        }
        for (auto j = n.first; j < n.first + n.count; ++j) {
            const auto& tri = triangles[j];
            JPH::uint32 set;
            const auto d = JPH::ClosestPoint::GetClosestPointOnTriangle(
                toJolt(points[tri[0]]) - p, toJolt(points[tri[1]]) - p, toJolt(points[tri[2]]) - p, set);
            if (const auto length2 = d.LengthSq(); length2 < best) {
                best = length2;
                nearest = d;
                face = &tri;
                feature = set;
            }
        }
        ++i;
    }
    if (!face)
        return {};
    const auto [ia, ib, ic] = *face;
    const auto a = toJolt(points[ia]) - p, b = toJolt(points[ib]) - p, c = toJolt(points[ic]) - p;
    const auto outward = (b - a).Cross(c - a).NormalizedOr(JPH::Vec3::sZero());
    const auto signedGap = -outward.Dot(nearest);
    const bool inside = signedGap < 0;
    const float gap = std::copysign(std::sqrt(best), signedGap);
    if (gap >= radius || gap < -thickness)
        return {};
    // At a smooth edge use the actual closest direction. At an open
    // boundary a distant point beyond the rim is not inside the body.
    if (inside && feature != 7 && signedGap * signedGap < .25f * best)
        return {};
    auto normal = outward;
    if (feature != 7 && best > 1.e-12f)
        normal = nearest / -gap;
    float u, v, w;
    if (!JPH::ClosestPoint::GetBaryCentricCoordinates(a - nearest, b - nearest, c - nearest, u, v, w))
        return {};
    const auto weights = glm::max(Vec3(u, v, w), Vec3(0));
    return {*face, fromJolt(normal), weights / (weights.x + weights.y + weights.z), radius - gap};
}
} // namespace ifscape::articulation
