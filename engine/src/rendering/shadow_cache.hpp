#pragma once

#include "lighting.hpp"
#include "model.hpp"

namespace ifscape::render {
// Persistent depth already lives in the light's texture. Keep exact draw
// descriptions and a conservative rectangle rather than another depth copy.
class ShadowCache {
  public:
    void clearFrame();
    void enable(bool requested);
    Json describe() const;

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
        float transition, alpha;
        bool doubleSided;
        bool operator==(const Caster&) const = default;
    };
    struct Entry {
        Caster stamp;
        Area area;
    };
    struct Layer {
        std::vector<Entry> fixed;
        Mat4 matrix{1};
        Area moving;
        unsigned revision{};
        bool valid{};
    };
    std::array<Layer, 3 + LightGrid::maxSpots> layers_;
    std::vector<Area> footprints_;
    bool enabled_{};
    int reused_{}, partial_{}, full_{}, savedCasters_{};
    uint64_t pixels_{}, changed_{}, savedTriangles_{};
    static Area bounds(const ShadowView& view, const Box& box, const Mat4& transform, Vec4 wind);
    static Area complete(int size) { return {0, 0, size, size}; }
};
} // namespace ifscape::render
