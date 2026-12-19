#pragma once
#include "gl.hpp"

namespace ifscape::render {
class Effects {
public:
    Effects(Assets& assets,Textures& textures);
    int draw(const Context& c,const Mat4& vp);
private:
    struct Vertex { Vec3 position; Vec2 uv; Vec4 color; float mode; };
    struct Run { GLuint texture; int first,count; };
    Program shader_;
    Textures& textures_;
    Buffer vertices_;
    VertexArray array_;
    std::vector<Vertex> stream_;
    std::vector<Run> runs_;
    void submit(GLuint texture,const Vertex& a,const Vertex& b,const Vertex& c,const Vertex& d);
};
} // namespace ifscape::render
