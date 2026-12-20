#pragma once
#include "graphics.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <tuple>

namespace ifscape::render {
// Explicit screen regions are independent of rendering. They win point picks
// but never contribute pixels to an area selection.
template <class Visible>
Pick resolvePick(const Context& c, Vec2 point, int w, int h, std::optional<Rect> area, Visible&& visible) {
    if (w <= 0 || h <= 0 || !c.screen().contains(point))
        return {};
    Pick result;
    if (!area && !c.regions().empty()) {
        const ScreenRegion* top = nullptr;
        for (const auto& [id, region] : c.regions()) {
            if (!region.bounds.contains(point))
                continue;
            if (top && std::pair{region.layer, region.order} <= std::pair{top->layer, top->order})
                continue;
            top = &region;
            result.id = id;
        }
        if (top) {
            result.bounds = top->bounds;
            result.region = {{"layer", top->layer}, {"order", top->order}};
            return result;
        }
    }
    result = visible(Viewport::fit(w, h, c.width, c.height));
    if (area) {
        // Order by geometric intersection, then front-most layer and
        // submission order. Do not add these to visible pixel counts.
        struct Candidate {
            std::string id;
            double area;
            int layer, order;
        };
        std::vector<Candidate> candidates;
        for (const auto& [id, region] : c.regions()) {
            const auto r = region.bounds;
            const double x = std::min(double(r.x) + r.w, double(area->x) + area->w) - std::max(r.x, area->x);
            const double y = std::min(double(r.y) + r.h, double(area->y) + area->h) - std::max(r.y, area->y);
            if (x > 0 && y > 0)
                candidates.push_back({id, x * y, region.layer, region.order});
        }
        std::sort(candidates.begin(), candidates.end(), [](const auto& a, const auto& b) {
            return std::tie(a.area, a.layer, a.order) > std::tie(b.area, b.layer, b.order);
        });
        for (const auto& item : candidates)
            result.regionCandidates.push_back(
                {{"id", item.id}, {"area", item.area}, {"layer", item.layer}, {"order", item.order}});
    }
    return result;
}

inline int samplePixel(float point, int size, int logical) {
    // Undo Viewport::map without losing a pixel to a float round-trip.
    const double p = double(point) * size / logical;
    const double nearest = std::round(p);
    const double tolerance = double(std::numeric_limits<float>::epsilon()) * size;
    return std::clamp(int(std::abs(p - nearest) <= tolerance ? nearest : p), 0, size - 1);
}

// ID, depth, and candidate counts all refer to visible fragments. Never
// infer a surface point from the object's origin, bounds or physics body.
// Surface depth is always published near=0, far=1. Unprojection must
// use the actual clip convention and projection used by the backend.
struct SurfaceDepth {
    Mat4 vp;
    double clip, normalized;
};
inline Json locate(const Context& c, const std::string& id, Viewport v, int x, int y, const SurfaceDepth* depth) {
    const auto& e = c.world.get(id);
    const auto m = c.world.matrix(id);
    const double u = (x + .5) / v.width, t = (y + .5) / v.height;
    const Vec2 pixel(float(u * c.width), float(t * c.height));
    Json result = {{"sample", {pixel.x, pixel.y}}};
    if (depth && e.mesh) {
        const auto p = glm::inverse(glm::dmat4(depth->vp)) * glm::dvec4(2. * u - 1, 1 - 2. * t, depth->clip, 1);
        if (std::abs(p.w) < 1e-9 || !std::isfinite(p.w))
            return nullptr;
        const auto world = p / p.w;
        const auto local = glm::inverse(glm::dmat4(m)) * world;
        result.update(Json{{"kind", "mesh"},
                           {"model", e.mesh->model},
                           {"depth", depth->normalized},
                           {"world", {world.x, world.y, world.z}},
                           {"local", {local.x, local.y, local.z}}});
    } else if (e.sprite) {
        const auto world = c.screenToWorld(pixel);
        const glm::mat2 axes{Vec2(m[0]), Vec2(m[1])};
        if (std::abs(glm::determinant(axes)) < 1e-10f)
            return nullptr;
        const auto local = glm::inverse(axes) * (world - Vec2(m[3]));
        result.update(Json{{"kind", "sprite"},
                           {"texture", e.sprite->texture},
                           {"layer", e.sprite->layer},
                           {"world", {world.x, world.y}},
                           {"local", {local.x, local.y}}});
    } else
        return nullptr;
    return result;
}

template <class Counts>
void appendCoverage(Pick& result, const std::vector<const std::string*>& names, const Counts& counts) {
    std::vector<size_t> order;
    for (size_t k = 1; k < counts.size(); ++k)
        if (counts[k])
            order.push_back(k);
    std::stable_sort(order.begin(), order.end(), [&](auto a, auto b) { return counts[a] > counts[b]; });
    for (const auto k : order)
        result.coverage.push_back({{"id", *names[k]}, {"pixels", counts[k]}});
}
} // namespace ifscape::render
