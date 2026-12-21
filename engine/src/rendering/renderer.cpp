#include "canvas.hpp"
#include "frame_data.hpp"
#include "native_device.hpp"
#include "stage.hpp"
#ifdef IFSCAPE_DEV
#include "pick.hpp"
#endif
#include <algorithm>
#include <stdexcept>

namespace ifscape::render {
namespace {
class Renderer final : public FrameRenderer {
  public:
    explicit Renderer(Assets& assets) : assets_(assets),textures_(assets),canvas_(assets,textures_) {}
    ~Renderer() override { glUseProgram(0); glBindVertexArray(0); }
    void prefetch(const std::vector<MediaHint>& hints, size_t limit) override { textures_.prefetch(hints, limit); }
    void trim(const Assets::Names& keep) override {
        std::set<const Texture*> referenced;
        if (stage_)
            stage_->trim(keep, referenced);
        textures_.trim(keep, referenced);
    }
    void prepare(const Context& c,const Json& preload) override {
        textures_.pixelArt=c.pixelArt;
        for (const auto& item:preload) {
            const auto path=item.get<std::string>();
            const auto ext=assetExtension(path);
            if (ext==".png" || ext==".jpg" || ext==".jpeg")
                textures_.get(path);
            else if (ext == ".glb" || ext == ".gltf" || ext == ".ibl" || ext == ".look" || ext == ".instances" ||
                     ext == ".irradiance")
                stage().preload(path);
        }
        for (const auto& [id,e]:c.world.entities()) if (e.sprite) textures_.get(e.sprite->texture);
        for (const auto& particle:c.particles) {
            if (!particle.model.empty()) stage().preload(particle.model);
            else textures_.get(particle.texture);
        }
        for (const auto& cmd:c.ui.commands()) {
            if (cmd.kind==UI::Command::Image) textures_.get(cmd.content);
            if (cmd.kind==UI::Command::Lighting) canvas_.prepareLighting();
        }
        if (needsStage(c)) stage().prepare(c.world);
        checkGL("renderer initialization");
        if (stage_) stage_->clearFrame();
        calls_=0;
    }
    void draw(const Context& c, int w, int h, bool finish, FrameSample* sample, bool continuous, float) override {
        timer_.begin(sample != nullptr);
        width_=w; height_=h;
        glBindFramebuffer(GL_FRAMEBUFFER,0);
        glDisable(GL_SCISSOR_TEST);
        glDepthMask(GL_TRUE);
        glClearColor(.017f,.024f,.038f,1);
        glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
        auto v=Viewport::fit(w,h,c.width,c.height);
        v.y=h-v.y-v.height;
        glViewport(v.x,v.y,v.width,v.height);
        timer_.mark("clear");
        if (needsStage(c)) {
            if (!stage_) stage().prepare(c.world);
            calls_ = stage_->draw(c, v, continuous);
        } else {
            if (stage_) stage_->clearFrame();
            calls_=0;
        }
        calls_+=canvas_.draw(c);
        timer_.mark("canvas");
        if (continuous && textures_.pump())
            timer_.mark("streamUpload");
        if (sample)
            timer_.finish(*sample);
        else if (finish)
            glFinish();
        checkGL("draw frame");
    }
#ifdef IFSCAPE_DEV
    Pick pick(const Context& c,Vec2 point,int w,int h,std::optional<Rect> area) override {
        return resolvePick(c, point, w, h, area, [&](Viewport viewport) {
            Pick result;
            {
                PickState restore;
                auto* meshes = needsStage(c) ? &stage() : nullptr;
                result = pickVisible(c, viewport, point, meshes, canvas_, area);
            }
            checkGL("restore picking state");
            return result;
        });
    }
    void reviewImages(const Bytes& before,const Bytes& after) override {
        textures_.reviewImages(before,after);
    }
#endif
#ifndef IFSCAPE_RELEASE
#ifndef __EMSCRIPTEN__
    Bytes probe(const Context& c,const Json& settings,Json& report) override {
        return stage().probe(c,settings,report);
    }
#endif
#endif
    Json stats() const override {
        Json result = {{"renderer", reinterpret_cast<const char*>(glGetString(GL_RENDERER))},
                       {"version", reinterpret_cast<const char*>(glGetString(GL_VERSION))},
                       {"textures", textures_.count()},
                       {"textureBytesEstimate", textures_.bytes()},
                       {"textureAliases", textures_.aliases()},
                       {"textureBytesSaved", textures_.sharedBytes()},
                       {"objects", liveObjects},
                       {"glyphs", canvas_.glyphCount()}};
        textures_.describeCooked(result);
        textures_.describeStream(result);
#ifdef __EMSCRIPTEN__
        result["device"] = {{"backend", "WebGL"}, {"path", "webgl2"}, { "compute", false }};
#else
        result["device"] = device().describe();
#endif
        if (stage_) result["stage"]=stage_->stats();
        return result;
    }
    int drawCalls() const override { return calls_; }
private:
  std::pair<int, int> frameSize() const override { return {width_, height_}; }
  void copyPixels(std::span<uint8_t> target) const override {
      const size_t row = size_t(width_) * 4;
      auto* raw = target.data();
      glPixelStorei(GL_PACK_ALIGNMENT, 1);
      glReadPixels(0, 0, width_, height_, GL_RGBA, GL_UNSIGNED_BYTE, raw);
      checkGL("capture");
      for (size_t y = 0; y < size_t(height_) / 2; ++y)
          std::swap_ranges(raw + row * y, raw + row * (y + 1), raw + row * (height_ - 1 - y));
  }
    Stage& stage() {
        if (!stage_)
            stage_ = std::make_unique<Stage>(assets_, textures_, timer_);
        return *stage_;
    }
    Assets& assets_;
    Textures textures_;
    Canvas canvas_;
    FrameTimer timer_;
    std::unique_ptr<Stage> stage_;
    int width_{},height_{},calls_{};
};
} // namespace
std::unique_ptr<Graphics> createRenderer(Assets& assets) { return std::make_unique<Renderer>(assets); }
} // namespace ifscape::render
