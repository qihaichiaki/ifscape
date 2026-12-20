#pragma once
#include "gl.hpp"
#include "quad_list.hpp"

namespace ifscape::render {
class Canvas {
public:
    Canvas(Assets& store,Textures& textures);
    void prepareLighting();
    int draw(const Context& ctx);
#ifdef IFSCAPE_DEV
    Program pickShader() const { return Program(program_,Program::PickShader::Sprite); }
    void pick(const Context& ctx,Program& program,const PickPalette& ids);
#endif
    size_t glyphCount() const { return list_.glyphCount(); }

  private:
    Program program_;
    Assets& store_;
    std::optional<Program> lighting_;
    VertexArray vao_;
    Buffer vbo_;
    QuadList list_;
    int flush(const Context&, Program&, bool picking);
    void illuminate(const UI&, const UI::Command&, Vec2);
};
} // namespace ifscape::render
