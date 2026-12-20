#include "stage.hpp"
#include "native_device.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render {
void ShadowCache::clearFrame() {
    reused_ = partial_ = full_ = savedCasters_ = 0;
    pixels_ = changed_ = savedTriangles_ = 0;
}
void ShadowCache::enable(bool requested) {
#ifdef __EMSCRIPTEN__
    enabled_ = false;
#else
    enabled_ = requested && device().compute;
#endif
    if (!enabled_)
        for (auto& layer : layers_)
            layer.valid = false;
}
Json ShadowCache::describe() const {
    size_t bytes = footprints_.capacity() * sizeof(Area);
    for (const auto& layer : layers_)
        bytes += layer.fixed.capacity() * sizeof(Entry);
    return {{"enabled", enabled_},
            {"reusedLayers", reused_},
            {"partialLayers", partial_},
            {"fullLayers", full_},
            {"totalTexels", pixels_},
            {"updatedTexels", changed_},
            {"savedCasters", savedCasters_},
            {"savedTriangles", savedTriangles_},
            {"cpuBytes", bytes}};
}
void ShadowCache::Area::include(const Area& area) {
    if (!area.pixels())
        return;
    if (!pixels())
        *this = area;
    else {
        left = std::min(left, area.left);
        bottom = std::min(bottom, area.bottom);
        right = std::max(right, area.right);
        top = std::max(top, area.top);
    }
}
bool ShadowCache::Area::overlaps(const Area& other) const {
    return other.left < right && other.bottom < top && other.right > left && other.top > bottom;
}

ShadowCache::Area ShadowCache::bounds(const ShadowView& view, const Box& box, const Mat4& transform, Vec4 wind) {
    const int n = view.target.resolution();
    // Bound X,Y and W independently. A box that reaches the eye plane must
    // be treated as unbounded even when most of its vertices are behind it.
    const Mat4 m = view.vp * transform;
    const Vec4 c = m * Vec4(box.center, 1);
    const Vec4 r = glm::abs(m[0]) * box.half.x + glm::abs(m[1]) * box.half.y + glm::abs(m[2]) * box.half.z + wind;
    if (!(c.w - r.w > 1e-5f))
        return complete(n);
    const Vec2 lo = Vec2(c - r), hi = Vec2(c + r);
    const Vec2 a = glm::min(lo / (c.w - r.w), lo / (c.w + r.w));
    const Vec2 b = glm::max(hi / (c.w - r.w), hi / (c.w + r.w));
    if (!std::isfinite(a.x + a.y + b.x + b.y))
        return complete(n);
    const auto pixel = [&](float p) { return int(std::clamp(p * .5f + .5f, 0.f, 1.f) * n); };
    // Two guard texels for roundoff in CPU and rasterizer clipping.
    return {std::max(0, pixel(a.x) - 2), std::max(0, pixel(a.y) - 2), std::min(n, pixel(b.x) + 3),
            std::min(n, pixel(b.y) + 3)};
}

void Stage::drawShadow(ShadowView view, int slot) {
    using Cache = ShadowCache;
    buildQueue(view.vp, Pass::Shadow);
    auto& h = history_;
    auto& layer = h.layers_[slot];
    const int size = view.target.resolution();
    const auto full = Cache::complete(size);
    h.pixels_ += full.pixels();
    const bool reusable = h.enabled_ && queue_.size() <= 16384;
    const bool matching =
        reusable && layer.valid && layer.revision == view.target.revision() && layer.matrix == view.vp;
    layer.valid = false;
    Cache::Area dirty = matching ? layer.moving : full;
    layer.moving = {};
    if (reusable) {
        const auto rows = glm::transpose(view.vp);
        Vec4 wind(0);
        for (int i = 0; i < 4; ++i)
            wind[i] = glm::length(Vec3(rows[i])) * glm::length(wind_) * 1.25f;
        h.footprints_.resize(queue_.size());
        size_t index = 0;
        for (size_t i = 0; i < queue_.size(); ++i) {
            const auto& item = *queue_[i];
            const auto& s = *item.surface;
            const auto& mesh = *item.mesh;
            const auto& geometry = *item.geometry;
            auto& region = h.footprints_[i];
            // Poses, facial expressions and vertex animation can change the
            // depth without changing the entity matrix. Redraw both extents.
            if (item.palette || item.morph || (s.sway > 0 && wind_ != Vec2(0))) {
                region = Cache::bounds(view, item.box, item.transform, wind * s.sway);
                layer.moving.include(region);
                continue;
            }
            Cache::Caster stamp{item.transform, Vec4(0), geometry.drawOrder, 0, item.transition, 1, mesh.doubleSided};
            if (geometry.material.cutoff > 0) {
                stamp.texture = item.base ? item.base->id() : 0;
                stamp.mapping = Vec4(s.uvScale, s.uvOffset + Vec2(glm::fract(glm::dvec2(s.scroll) * time_)));
                stamp.alpha = mesh.color.a * s.color.a;
            }
            if (index < layer.fixed.size()) {
                auto& last = layer.fixed[index];
                if (matching && last.stamp == stamp) {
                    region = last.area;
                    ++index;
                    continue;
                }
                dirty.include(last.area);
            } else
                layer.fixed.emplace_back();
            region = Cache::bounds(view, item.box, item.transform, Vec4(0));
            layer.fixed[index++] = {stamp, region};
            dirty.include(region);
        }
        // Deletions must clear the caster at its previous position, including
        // the last item in a layer. An empty queue can still require a clear.
        for (size_t i = index; i < layer.fixed.size(); ++i)
            dirty.include(layer.fixed[i].area);
        layer.fixed.resize(index);
        dirty.include(layer.moving);
        layer.matrix = view.vp;
        layer.revision = view.target.revision();
    }
    const auto save = [&](const Item& item) {
        ++h.savedCasters_;
        h.savedTriangles_ += item.geometry->count / 3;
    };
    if (!dirty.pixels()) {
        for (auto* item : queue_)
            save(*item);
        ++h.reused_;
        layer.valid = true;
        return;
    }
    // Keep the full-size projection and viewport. Dithered LOD coverage and
    // alpha-mask texture derivatives then remain identical to a fresh layer.
    const bool partial = dirty.pixels() < full.pixels();
    struct Scissor {
        bool active;
        ~Scissor() {
            if (active)
                glDisable(GL_SCISSOR_TEST);
        }
    } restore{partial};
    if (partial) {
        ++h.partial_;
        size_t n = 0;
        for (size_t i = 0; i < queue_.size(); ++i) {
            if (dirty.overlaps(h.footprints_[i]))
                queue_[n++] = queue_[i];
            else
                save(*queue_[i]);
        }
        queue_.resize(n);
        glEnable(GL_SCISSOR_TEST);
        glScissor(dirty.left, dirty.bottom, dirty.right - dirty.left, dirty.top - dirty.bottom);
    } else
        ++h.full_;
    h.changed_ += dirty.pixels();
    view.target.begin(view.layer);
    if (!queue_.empty())
        renderPass(depth_, view.vp, Pass::Shadow);
    layer.valid = reusable;
}
} // namespace ifscape::render
