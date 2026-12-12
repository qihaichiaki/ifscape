#pragma once
#include "gl.hpp"
#include <unordered_map>

namespace ifscape::render {
// Batches only adjacent draws with the same texture. Alpha order is preserved.
class Canvas {
public:
    Canvas(Assets& store,Textures& textures);
    int draw(const Context& ctx);
    size_t glyphCount() const { return font_.size(); }
private:
    struct Vertex { Vec3 p; Vec2 uv; Color tint; Vec2 local, extent; float mode; };
    struct Run { GLuint texture; int first, count; };
    struct Glyph { Rect uv; Vec2 offset, size; float advance; };
    Program program_;
    VertexArray vao_;
    Buffer vbo_;
    Textures& textures_;
    const Texture& atlas_;
    float fontSize_{}, baseline_{};
    std::unordered_map<uint32_t,Glyph> font_;
    std::vector<Vertex> vertices_;
    std::vector<Run> runs_;
    Vec2 resolution_{};
    int flush();
    void quad(const Texture& texture,Vec2 corner,Vec2 down,Vec2 across,Rect uv,Color tint,float mode,float depth);
    void image(const Texture& texture,Rect r,Color tint,float angle=0,Rect uv={0,0,1,1},float mode=0,float z=.5f);
    void text(const UI::Command& command);
    void sprites(const Context& ctx);
    void particles(const Context& ctx,bool three);
};
} // namespace ifscape::render
