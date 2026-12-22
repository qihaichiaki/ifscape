#include "skin_shape.hpp"
#include "jolt.hpp"
#include <Jolt/AABBTree/AABBTreeBuilder.h>
#include <Jolt/Geometry/ClosestPoint.h>
#include <Jolt/Geometry/RayAABox.h>
#include <Jolt/Geometry/RayTriangle.h>
#include <Jolt/Physics/Collision/ActiveEdges.h>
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

void SkinShape::refit(std::span<const Vec3> points, std::vector<Bounds>& bounds, std::span<const Vec3> moves) const {
    if (points.size() != vertices || (!moves.empty() && moves.size() != vertices))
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
                for (auto index : triangles[j]) {
                    box.Encapsulate(toJolt(points[index]));
                    if (!moves.empty())
                        box.Encapsulate(toJolt(points[index] + moves[index]));
                }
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

void SkinShape::predict(std::span<const Vec3> points, std::span<const Vec3> moves, std::span<const Bounds> bounds,
                        std::span<const Vec3> probes, std::span<const Vec3> travel, std::vector<Hit>& hits,
                        float radius, float thickness, std::optional<Vec3> inside) const {
    JPH_ASSERT(points.size() == vertices && moves.size() == vertices && bounds.size() == nodes.size() &&
               probes.size() == travel.size());
    hits.resize(probes.size());
    const auto query = [&](Vec3 point, Vec3 delta) {
        if (!inside) {
            auto touching = contact(points, bounds, point, radius, thickness);
            if (touching.depth > 0)
                return touching;
        }
        return sweep(points, moves, bounds, point, delta, radius, inside);
    };
#ifdef _MSC_VER
    if (probes.size() >= 256) {
        std::transform(std::execution::par, probes.begin(), probes.end(), travel.begin(), hits.begin(), query);
        return;
    }
#endif
    std::transform(probes.begin(), probes.end(), travel.begin(), hits.begin(), query);
}

// Advance a surface sample against a triangle whose three vertices can
// move independently. Re-evaluate the nearest feature at each iterate.
// Until the fastest vertex reaches the separating plane no other point
// of this linear triangle can touch the sphere. No rest normals required.
SkinShape::Hit SkinShape::sweep(std::span<const Vec3> points, std::span<const Vec3> moves,
                                std::span<const Bounds> bounds, Vec3 point, Vec3 travel, float radius,
                                std::optional<Vec3> inside) const {
    using V = JPH::Vec3;
    const auto p = toJolt(point), dp = toJolt(travel);
    Bounds query(p, p);
    query.Encapsulate(p + dp);
    query.ExpandBy(V::sReplicate(radius));
    const auto outward = p - toJolt(inside.value_or(point));
    Hit hit;
    float earliest = 1;
    for (unsigned i = 0; i < nodes.size();) {
        const auto& node = nodes[i];
        if (!bounds[i].Overlaps(query)) {
            i = node.skip;
            continue;
        }
        for (auto j = node.first; j < node.first + node.count; ++j) {
            const auto& face = triangles[j];
            const auto [ia, ib, ic] = face;
            const auto a0 = toJolt(points[ia]) - p, da = toJolt(moves[ia]) - dp;
            const auto b0 = toJolt(points[ib]) - p, db = toJolt(moves[ib]) - dp;
            const auto c0 = toJolt(points[ic]) - p, dc = toJolt(moves[ic]) - dp;
            const float tolerance = radius * 1.e-4f;
            float time = 0;
            for (int k = 0; k < 12; ++k) {
                const auto a = a0 + da * time, b = b0 + db * time, c = c0 + dc * time;
                JPH::uint32 feature;
                const auto q = JPH::ClosestPoint::GetClosestPointOnTriangle(a, b, c, feature);
                const auto length = q.Length();
                if (length <= 1.e-8f)
                    break;
                auto axis = -q / length;
                if (length > radius + tolerance) {
                    const auto approach = std::max({axis.Dot(da), axis.Dot(db), axis.Dot(dc)});
                    if (approach <= 0)
                        break;
                    time += (length - radius) / approach;
                    if (time >= earliest)
                        break;
                    continue;
                }
                // These samples live outside the garment. A folded back
                // face passing on the far side cannot pull them inwards.
                const auto normal = (b - a).Cross(c - a);
                const auto direction = inside ? outward + dp * time : normal;
                if (axis.Dot(direction) <= 0)
                    break;
                float u, v, w;
                if (!JPH::ClosestPoint::GetBaryCentricCoordinates(a - q, b - q, c - q, u, v, w))
                    break;
                Vec3 bary = glm::max(Vec3(u, v, w), Vec3(0));
                bary /= bary.x + bary.y + bary.z;
                const auto relative = da * bary.x + db * bary.y + dc * bary.z;
                // The thin surface can be approached from either side of
                // a fold. Triangulation edges are not catches for a sleeve.
                if (feature != 7) {
                    auto n = normal.NormalizedOr(axis);
                    if (n.Dot(axis) < 0)
                        n = -n;
                    axis = JPH::ActiveEdges::FixNormal(a, b, c, n, 0, q, axis, relative);
                    if (axis.Dot(direction) <= 0)
                        break;
                }
                const auto depth = radius + axis.Dot(q + (1.f - time) * relative);
                if (depth > 0 && (time < earliest || (time == earliest && depth > hit.depth))) {
                    hit = {face, fromJolt(axis), bary, depth, true};
                    earliest = time;
                }
                break;
            }
        }
        ++i;
    }
    return hit;
}
} // namespace ifscape::articulation
