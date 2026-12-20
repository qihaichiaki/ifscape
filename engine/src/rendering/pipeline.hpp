#pragma once
#include "grading.hpp"
#include "gl.hpp"
#include "frame_timer.hpp"
#include <array>

namespace ifscape::render {
class LightGrid;
// Handles own their GL names. Reallocate storage only on changes in output
// dimensions or attachment formats, and never sample an attached image.
class Target {
public:
  void resize(int w, int h, bool hdr, bool depth, bool red = false);
  void bind() const;
  void pairWith(const Target& other) const;
  void unpair() const;
  void copyTo(const Target& dst, bool depth = true) const;
  void resolve(GLuint source) const;
  void color(int unit) const;
  void prefilter();
  void depth(int unit) const;
  int width() const { return width_; }
  int height() const { return height_; }
  size_t bytes() const;
private:
    Framebuffer fbo_;
    Image color_;
    std::optional<Image> depth_;
    int width_=0,height_=0;
    bool floatColor_ = false, mipped_ = false, red_ = false;
};

// Resolve after opaque shading for temporal reconstruction. In the spatial
// path, retain multisampling through refraction, glass and particles.
class Multisample {
public:
  void resize(int w, int h, bool hdr, int samples, bool temporal);
  void bind() const;
  void drawMotion(bool enabled) const;
  void sampleMotion(int unit) const;
  void resolve(const Target& target) const;
  int samples() const { return samples_; }
  size_t bytes() const;

private:
    Framebuffer fbo_;
    std::optional<Renderbuffer> color_,depth_;
    std::optional<Image> velocities_;
    bool temporal_{};
    int width_=0,height_=0,requested_=1,samples_=1;
    bool floatColor_=false;
};

// These post passes operate entirely on linear light. The MSAA depth is
// resolved once before the scene is split into foreground and background.
class Lens {
public:
    explicit Lens(Assets& assets);
    void prepare(int w,int h,bool hdr);
    Vec2 begin(Program& grade,const Camera3D& camera) const;
    int resolve(const Target& output, Vec4 grading, Grading& color, const Environment& env);
    size_t bytes() const;
    void release() { buffers_.reset(); }
private:
    Program split_,tiles_,discs_,resolve_;
    struct Buffers { Target light,nearIn,farIn,tiles,nearOut,farOut; };
    std::optional<Buffers> buffers_;
    float radius_{};
    int tile_{};
};

class Pipeline {
public:
  Pipeline(Assets& assets, FrameTimer& timer);
  Grading color;
  // Opaque scene, separate destination for depth-aware water, planar reflection.
  Target scene;
  Multisample coverage;
  std::optional<Target> water, reflection, mirror;
  void resize(Viewport viewport, const World& world, bool temporal = false, bool horizon = false);
  void beginWater() const;
  int finish(const Context& c, Viewport viewport, const Target& surface, const LightGrid& lights,
             const std::function<void(Vec2)>& focus);
  bool hdr() const { return hdr_; }
  size_t bytes() const;
private:
    static constexpr int levels=5;
    bool hdr_=true;
    bool temporal_ = false;
    bool horizon_ = false;
    VertexArray screen_;
    Assets& assets_;
    FrameTimer& timer_;
    Program down_,up_,grade_,present_;
    std::optional<Program> scatter_;
    std::optional<Lens> lens_;
    std::optional<Target> volume_;
    std::optional<std::array<Target,levels>> bloom_;
    Target graded_;
};
} // namespace ifscape::render
