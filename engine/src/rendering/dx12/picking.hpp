#pragma once
#include "indirect.hpp"

namespace ifscape::render::dx12 {
// A development-only, lazy pass. No dependency on DXR, post-processing or
// temporal history. Commands share the player's device and resident assets.
class Picking {
    Device& d_;
    Indirect indirect_;
    Pipeline mesh_, sprite_, point_, bounds_;
    struct Tile {
        Tile(Device&, int, int);
        int width, height;
        Resource pixels, depth;
        View view, z;
        Heap rtv, dsv;
    };
    std::unique_ptr<Tile> tile_;
    Resource output_, cpu_;
    size_t capacity_{}, transferred_{};
    void beginResults(size_t bytes);

  public:
    explicit Picking(Device&);
    Json stats() const;
    Pick run(CommandBatch&, const Context&, Viewport, Vec2, std::optional<Rect>, Scene*, QuadList&);
};
} // namespace ifscape::render::dx12
