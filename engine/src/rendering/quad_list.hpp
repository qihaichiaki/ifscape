#pragma once
#include "graphics.hpp"
#include <unordered_map>

namespace ifscape::render {
// Sheet IDs are local to one renderer and stable for a frame (or for the
// font lifetime). Only adjacent quads with identical state may coalesce.
struct QuadSheet {
    uint32_t id{};
    int width{}, height{};
    bool nearest{};
};
class QuadList {
  public:
    struct Vertex {
        Vec3 p;
        Vec2 uv;
        Color tint;
        Vec2 local, extent;
        float mode;
    };
    struct Run {
        QuadSheet sheet;
        int first, count;
        bool depth;
        const UI::Command* lighting;
    };
    using Lookup = std::function<QuadSheet(const std::string&)>;
    QuadList(Assets&, Lookup);
    void build(const Context&, bool worldParticles = true);
#ifdef IFSCAPE_DEV
    void pick(const Context&, const std::map<const Sprite*, Vec3>& ids);
#endif
    std::span<const Vertex> vertices() const { return vertices_; }
    std::span<const Run> runs() const { return runs_; }
    size_t glyphCount() const { return font_.size(); }

  private:
    struct Glyph {
        Rect uv;
        Vec2 offset, size;
        float advance;
        QuadSheet texture;
    };
    Lookup lookup_;
    QuadSheet white_;
    bool depth_{};
    const UI::Command* light_{};
    float fontSize_{}, baseline_{};
    std::unordered_map<uint32_t, Glyph> font_;
    std::vector<Vertex> vertices_;
    std::vector<Run> runs_;
    Vec2 resolution_{};
    void reset(const Context&);
    void quad(const QuadSheet& texture, Vec2 corner, Vec2 down, Vec2 across, Rect uv, Color tint, float mode,
              float depth, const UI::Command* gradient = nullptr);
    void image(const QuadSheet& texture, Rect r, Color tint, float angle = 0, Rect uv = {0, 0, 1, 1}, float mode = 0,
               float z = .5f);
    void text(const UI::Command& command);
#ifdef IFSCAPE_DEV
    void sprites(const Context& ctx, const std::map<const Sprite*, Vec3>* ids = nullptr);
#else
    void sprites(const Context& ctx);
#endif
    void particles(const Context& ctx, bool three);
};
} // namespace ifscape::render
