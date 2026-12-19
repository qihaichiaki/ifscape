#pragma once
#include "gl.hpp"
#include <array>

namespace ifscape::render {
// Handles own their GL names. Reallocate storage only on changes in output
// dimensions or attachment formats, and never sample an attached image.
class Target {
public:
    void resize(int w,int h,bool hdr,bool depth);
    void bind() const;
    void copyTo(const Target& dst) const;
    void color(int unit) const;
    void depth(int unit) const;
    int width() const { return width_; }
    int height() const { return height_; }
    size_t bytes() const;
private:
    Framebuffer fbo_;
    Image color_;
    std::optional<Image> depth_;
    int width_=0,height_=0;
    bool floatColor_=false;
};

class Pipeline {
public:
    explicit Pipeline(Assets& assets);
    // Opaque scene, separate destination for depth-aware water, planar reflection.
    Target scene;
    std::optional<Target> water, reflection;
    void resize(Viewport viewport,const World& world);
    int finish(const Context& c,Viewport viewport,const Target& surface);
    bool hdr() const { return hdr_; }
    size_t bytes() const;
private:
    static constexpr int levels=5;
    bool hdr_=true;
    VertexArray screen_;
    Program down_,up_,grade_,present_;
    std::optional<std::array<Target,levels>> bloom_;
    Target graded_;
};
} // namespace ifscape::render
