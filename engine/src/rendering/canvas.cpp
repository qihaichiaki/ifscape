#include "canvas.hpp"
#include <array>
#include <cstddef>

namespace ifscape::render {
Canvas::Canvas(Assets& store, Textures& textures)
    : program_(store, "quad.vert", "quad.frag"), store_(store), list_(store, [&textures](const std::string& name) {
          const auto& t = textures.get(name);
          return QuadSheet{t.id(), t.width, t.height, t.nearest};
      }) {
    using Vertex = QuadList::Vertex;
    glBindVertexArray(vao_.id());
    glBindBuffer(GL_ARRAY_BUFFER,vbo_.id());
    const auto bind=[](GLuint loc,GLint n,size_t offset){
        glEnableVertexAttribArray(loc);
        glVertexAttribPointer(loc,n,GL_FLOAT,GL_FALSE,sizeof(Vertex),reinterpret_cast<void*>(offset));
    };
    bind(0,3,offsetof(Vertex,p)); bind(1,2,offsetof(Vertex,uv)); bind(2,4,offsetof(Vertex,tint));
    bind(3,2,offsetof(Vertex,local)); bind(4,2,offsetof(Vertex,extent)); bind(5,1,offsetof(Vertex,mode));
    glBindVertexArray(0);
}
#ifdef IFSCAPE_DEV
void Canvas::pick(const Context& c,Program& program,const PickPalette& ids) {
    list_.pick(c, ids.sprites);
    flush(c, program, true);
}
#endif
void Canvas::prepareLighting() {
    if (!lighting_) lighting_.emplace(store_,"quad.vert","light2d.frag");
}
void Canvas::illuminate(const UI& ui, const UI::Command& cmd, Vec2 resolution) {
    // A single multiplicative pass. No off-screen surface, readback or
    // per-light draw. Keep following commands in their original order.
    prepareLighting();
    auto& shader=*lighting_;
    shader.use();
    shader.set("resolution", resolution);
    shader.set("count",int(cmd.lightCount));
    if (cmd.lightCount) {
        std::array<float,4*UI::maxLights> ellipse{};
        std::array<float,3*UI::maxLights> energy{};
        for (size_t i=0;i<cmd.lightCount;++i) {
            const auto& l=ui.light(cmd.firstLight+i);
            for (int k=0;k<2;++k) {
                ellipse[i*4+k]=l.center[k];
                ellipse[i*4+2+k]=1.f/l.radius[k];
            }
            for (int k=0;k<3;++k) energy[i*3+k]=l.color[k]*l.color.a*l.strength;
        }
        glUniform4fv(shader.location("ellipse[0]"),GLsizei(cmd.lightCount),ellipse.data());
        glUniform3fv(shader.location("energy[0]"),GLsizei(cmd.lightCount),energy.data());
    }
}
int Canvas::flush(const Context& c, Program& program, bool picking) {
    if (list_.vertices().empty())
        return 0;
    const Vec2 resolution(c.width, c.height);
    program.use();
    program.set("resolution", resolution);
    program.set("image", 0);
    glDisable(GL_CULL_FACE);
    glDisable(GL_DEPTH_TEST);
    if (picking)
        glDisable(GL_BLEND);
    else {
        glEnable(GL_BLEND);
        glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        glDepthMask(GL_FALSE);
    }
    glBindVertexArray(vao_.id());
    glBindBuffer(GL_ARRAY_BUFFER, vbo_.id());
    glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(list_.vertices().size_bytes()), list_.vertices().data(), GL_STREAM_DRAW);
    glActiveTexture(GL_TEXTURE0);
    bool depth = false;
    for (const auto& r : list_.runs()) {
        if (r.depth != depth) {
            if (r.depth)
                glEnable(GL_DEPTH_TEST);
            else
                glDisable(GL_DEPTH_TEST);
            depth = r.depth;
        }
        if (r.lighting) {
            illuminate(c.ui, *r.lighting, resolution);
            glBlendFuncSeparate(GL_DST_COLOR, GL_ZERO, GL_ZERO, GL_ONE);
        }
        glBindTexture(GL_TEXTURE_2D, r.sheet.id);
        glDrawArrays(GL_TRIANGLES, r.first, r.count);
        if (r.lighting) {
            glBlendFuncSeparate(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
            program.use();
        }
    }
    if (depth)
        glDisable(GL_DEPTH_TEST);
    if (!picking) {
        glDepthMask(GL_TRUE);
        glDisable(GL_BLEND);
    }
    glBindVertexArray(0);
    return int(list_.runs().size());
}
int Canvas::draw(const Context& c) {
    list_.build(c);
    return flush(c, program_, false);
}
} // namespace ifscape::render
