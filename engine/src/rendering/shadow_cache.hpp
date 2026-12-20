#pragma once

#include "lighting.hpp"
#include "model.hpp"

namespace ifscape::render {
// Persistent depth already lives in the light's texture. A busy, stationary
// projector can additionally retain the depth of its stable geometry.
class ShadowCache {
  public:
    void clearFrame();
    void enable(bool requested);
    Json describe() const;
    size_t gpuBytes() const;

  private:
    friend class Stage;
    struct Area {
        int left{}, bottom{}, right{}, top{};
        int pixels() const { return (right - left) * (top - bottom); }
        void include(const Area& area);
        bool overlaps(const Area& other) const;
    };
    struct Caster {
        Mat4 model;
        Vec4 mapping;
        unsigned primitive, texture;
        float transition, alpha, surfaceAlpha;
        bool doubleSided;
        uint64_t stream{};
        int first{};
        float terrainWeight{};
        bool operator==(const Caster&) const = default;
    };
    struct Entry {
        Caster stamp;
        Area area;
        int unchanged{};
        bool stored{};
    };
    struct Layer {
        std::vector<Entry> fixed;
        Mat4 matrix{1};
        Area moving;
        unsigned revision{};
        bool valid{};
        std::optional<Image> stationary;
        bool ready{};
        int cooldown{};
    };
    std::array<Layer, 3 + LightGrid::maxSpots + 6 * LightGrid::maxPoints> layers_;
    std::vector<Area> footprints_;
    std::vector<uint8_t> flags_;
    bool enabled_{};
    int reused_{}, partial_{}, full_{}, savedCasters_{};
    int built_{}, restored_{};
    uint64_t pixels_{}, changed_{}, savedTriangles_{};
    static Area bounds(const ShadowView& view, const Box& box, const Mat4& transform, Vec4 wind);
    static Area complete(int size) { return {0, 0, size, size}; }
    static void copy(const ShadowView&, const Image&, Area, bool save);
};
} // namespace ifscape::render
