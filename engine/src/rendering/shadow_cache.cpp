#include "stage.hpp"
#include "native_device.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render {
void ShadowCache::clearFrame() {
    reused_ = partial_ = full_ = savedCasters_ = 0;
    built_ = restored_ = 0;
    pixels_ = changed_ = savedTriangles_ = 0;
}
void ShadowCache::enable(bool requested) {
#ifdef __EMSCRIPTEN__
    enabled_ = false;
#else
    enabled_ = requested && device().compute;
#endif
    if (!enabled_)
        for (auto& layer : layers_) {
            layer.valid = false;
            layer.ready = false;
            layer.stationary.reset();
        }
}
size_t ShadowCache::gpuBytes() const {
    size_t result = 0;
    for (size_t i = 0; i < layers_.size(); ++i)
        if (layers_[i].stationary) {
            const int size = i < 3 + LightGrid::maxSpots ? LightGrid::resolution : LightGrid::pointSize;
            result += size * size * 4;
        }
    return result;
}
Json ShadowCache::describe() const {
    size_t bytes = footprints_.capacity() * sizeof(Area) + flags_.capacity();
    for (const auto& layer : layers_)
        bytes += layer.fixed.capacity() * sizeof(Entry);
    return {{"enabled", enabled_},           {"reusedLayers", reused_},
            {"partialLayers", partial_},     {"fullLayers", full_},
            {"totalTexels", pixels_},        {"updatedTexels", changed_},
            {"savedCasters", savedCasters_}, {"savedTriangles", savedTriangles_},
            {"baseBuilds", built_},          {"baseRestores", restored_},
            {"gpuBytes", gpuBytes()},        {"cpuBytes", bytes}};
}

void ShadowCache::copy(const ShadowView& view, const Image& saved, Area r, bool save) {
#ifndef __EMSCRIPTEN__
    const auto transfer = device().copyImage;
    const auto image = view.target.texture();
    const int w = r.right - r.left, h = r.top - r.bottom;
    if (save)
        transfer(image, GL_TEXTURE_2D_ARRAY, 0, view.x() + r.left, view.y() + r.bottom, view.layer, saved.id(),
                 GL_TEXTURE_2D, 0, r.left, r.bottom, 0, w, h, 1);
    else
        transfer(saved.id(), GL_TEXTURE_2D, 0, r.left, r.bottom, 0, image, GL_TEXTURE_2D_ARRAY, 0, view.x() + r.left,
                 view.y() + r.bottom, view.layer, w, h, 1);
#endif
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
    const int n = view.size();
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
    const int size = view.size();
    const auto full = Cache::complete(size);
    h.pixels_ += full.pixels();
    const bool reusable = h.enabled_ && queue_.size() <= 16384;
    const bool matching =
        reusable && layer.valid && layer.revision == view.target.revision() && layer.matrix == view.vp;
    layer.valid = false;
    bool restoreBase = matching && layer.ready;
    layer.ready = false;
    if (!matching)
        layer.cooldown = 3;
    else if (layer.cooldown)
        --layer.cooldown;
    int stationaryCount = 0;
    uint64_t stableTriangles = 0;
    Cache::Area dirty = matching ? layer.moving : full;
    layer.moving = {};
    if (reusable) {
        const auto rows = glm::transpose(view.vp);
        Vec4 wind(0);
        for (int i = 0; i < 4; ++i)
            wind[i] = glm::length(Vec3(rows[i])) * glm::length(wind_) * 1.25f;
        h.footprints_.resize(queue_.size());
        h.flags_.resize(queue_.size());
        size_t index = 0;
        for (size_t i = 0; i < queue_.size(); ++i) {
            h.flags_[i] = 0;
            const auto& item = *queue_[i];
            const auto& s = *item.surface;
            const auto& mesh = *item.mesh;
            const auto& geometry = *item.geometry;
            auto& region = h.footprints_[i];
            // Poses, facial expressions and vertex animation can change the
            // depth without changing the entity matrix. Redraw both extents.
            if (item.palette || item.morph || (s.sway > 0 && wind_ != Vec2(0)) || item.band != Vec4(0)) {
                region = Cache::bounds(view, item.box, item.transform, wind * s.sway);
                layer.moving.include(region);
                continue;
            }
            Cache::Caster stamp{item.transform,  Vec4(0), geometry.drawOrder, 0, item.transition, 1, 1,
                                mesh.doubleSided};
            stamp.terrainWeight = item.terrainWeight;
            if (item.stream) {
                stamp.stream = item.stream->identity;
                stamp.first = item.first;
            }
            if (geometry.material.cutoff > 0) {
                stamp.texture = item.base ? item.base->id() : 0;
                stamp.mapping = Vec4(s.uvScale, s.uvOffset + Vec2(glm::fract(glm::dvec2(s.scroll) * time_)));
                stamp.alpha = mesh.color.a;
                stamp.surfaceAlpha = s.color.a;
            }
            if (index < layer.fixed.size()) {
                auto& last = layer.fixed[index];
                if (matching && last.stamp == stamp) {
                    region = last.area;
                    if (last.unchanged < 3)
                        ++last.unchanged;
                    if (last.unchanged >= 3) {
                        h.flags_[i] |= 1;
                        ++stationaryCount;
                        stableTriangles += uint64_t(geometry.count / 3) * item.count;
                    }
                    if (last.stored)
                        h.flags_[i] |= 2;
                    ++index;
                    continue;
                }
                if (last.stored)
                    restoreBase = false;
                dirty.include(last.area);
            } else
                layer.fixed.emplace_back();
            region = Cache::bounds(view, item.box, item.transform, Vec4(0));
            layer.fixed[index++] = {stamp, region};
            dirty.include(region);
        }
        // Deletions must clear the caster at its previous position, including
        // the last item in a layer. An empty queue can still require a clear.
        for (size_t i = index; i < layer.fixed.size(); ++i) {
            if (layer.fixed[i].stored)
                restoreBase = false;
            dirty.include(layer.fixed[i].area);
        }
        layer.fixed.resize(index);
        dirty.include(layer.moving);
        layer.matrix = view.vp;
        layer.revision = view.target.revision();
    }
    const auto save = [&](const Item& item) {
        ++h.savedCasters_;
        h.savedTriangles_ += uint64_t(item.geometry->count / 3) * item.count;
    };
    if (!dirty.pixels()) {
        for (auto* item : queue_)
            save(*item);
        ++h.reused_;
        layer.valid = true;
        layer.ready = restoreBase;
        return;
    }
    // Split static and moving depth only for busy projectors. Build at most
    // one base per frame; a changing lamp gets no additional GPU allocation.
    // Large directional cascades continue to use in-place scissored updates.
#ifndef __EMSCRIPTEN__
    if (matching && !restoreBase && slot >= 3 && device().copyImage && !layer.cooldown && !h.built_ &&
        dirty.pixels() > full.pixels() / 6 && (stationaryCount >= 10 || stableTriangles >= 24000)) {
        if (!layer.stationary) {
            layer.stationary.emplace();
            glActiveTexture(GL_TEXTURE0);
            glBindTexture(GL_TEXTURE_2D, layer.stationary->id());
            glTexImage2D(GL_TEXTURE_2D, 0, GL_DEPTH_COMPONENT24, size, size, 0, GL_DEPTH_COMPONENT, GL_UNSIGNED_INT,
                         nullptr);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
            glBindTexture(GL_TEXTURE_2D, 0);
        }
        for (auto& entry : layer.fixed)
            entry.stored = entry.unchanged >= 3;
        const auto divide = [&](bool stationary) {
            size_t n = 0;
            for (size_t i = 0; i < queue_.size(); ++i)
                if (bool(h.flags_[i] & 1) == stationary)
                    queue_[n++] = queue_[i];
            queue_.resize(n);
        };
        view.begin();
        const auto all = queue_;
        divide(true);
        renderPass(depth_, view.vp, Pass::Shadow);
        // End the depth pass before copying a subregion of its attachment.
        // Resume with the tile's viewport and depth layer explicitly bound.
        glBindFramebuffer(GL_FRAMEBUFFER, 0);
        Cache::copy(view, *layer.stationary, full, true);
        view.begin(false);
        queue_ = all;
        divide(false);
        if (!queue_.empty())
            renderPass(depth_, view.vp, Pass::Shadow);
        checkGL("stationary shadow cache");
        ++h.full_;
        ++h.built_;
        h.changed_ += full.pixels();
        layer.cooldown = 12;
        layer.ready = layer.valid = true;
        return;
    }
#endif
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
        glEnable(GL_SCISSOR_TEST);
        glScissor(view.x() + dirty.left, view.y() + dirty.bottom, dirty.right - dirty.left, dirty.top - dirty.bottom);
    } else
        ++h.full_;
    if (partial || restoreBase) {
        size_t n = 0;
        for (size_t i = 0; i < queue_.size(); ++i) {
            if (!(restoreBase && (h.flags_[i] & 2)) && (!partial || dirty.overlaps(h.footprints_[i])))
                queue_[n++] = queue_[i];
            else
                save(*queue_[i]);
        }
        queue_.resize(n);
    }
    h.changed_ += dirty.pixels();
    if (restoreBase) {
        glBindFramebuffer(GL_FRAMEBUFFER, 0);
        Cache::copy(view, *layer.stationary, dirty, false);
        ++h.restored_;
    }
    view.begin(!restoreBase, partial);
    if (!queue_.empty())
        renderPass(depth_, view.vp, Pass::Shadow);
    layer.ready = restoreBase;
    layer.valid = reusable;
}
} // namespace ifscape::render
