#include "canvas.hpp"
#include "stage.hpp"
#ifdef IFSCAPE_DEV
#include "pick.hpp"
#endif
#include <stdexcept>

namespace ifscape::render {
namespace {
class Renderer final : public Graphics {
public:
    explicit Renderer(Assets& assets) : assets_(assets),textures_(assets),canvas_(assets,textures_) {}
    ~Renderer() override { glUseProgram(0); glBindVertexArray(0); }
    void prepare(const Context& c,const Json& preload) override {
        textures_.pixelArt=c.pixelArt;
        for (const auto& item:preload) {
            const auto path=item.get<std::string>();
            const auto ext=assetExtension(path);
            if (ext==".png" || ext==".jpg" || ext==".jpeg")
                textures_.get(path);
        }
        for (const auto& [id,e]:c.world.entities()) if (e.sprite) textures_.get(e.sprite->texture);
        for (const auto& particle:c.particles) textures_.get(particle.texture);
        for (const auto& cmd:c.ui.commands()) if (cmd.kind==UI::Command::Image) textures_.get(cmd.content);
        if (hasMeshes(c.world)) stage().prepare(c.world);
        checkGL("renderer initialization");
        if (stage_) stage_->clearFrame();
        calls_=0;
    }
    void draw(const Context& c,int w,int h,bool finish) override {
        width_=w; height_=h;
        glBindFramebuffer(GL_FRAMEBUFFER,0);
        glDisable(GL_SCISSOR_TEST);
        glDepthMask(GL_TRUE);
        glClearColor(.017f,.024f,.038f,1);
        glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT);
        auto v=Viewport::fit(w,h,c.width,c.height);
        v.y=h-v.y-v.height;
        glViewport(v.x,v.y,v.width,v.height);
        if (hasMeshes(c.world)) {
            if (!stage_) stage().prepare(c.world);
            calls_=stage_->draw(c,v);
        } else {
            if (stage_) stage_->clearFrame();
            calls_=0;
        }
        calls_+=canvas_.draw(c);
        if (finish) glFinish();
        checkGL("draw frame");
    }
#ifdef IFSCAPE_DEV
    Pick pick(const Context& c,Vec2 point,int w,int h,std::optional<Rect> area) override {
        if (w<=0 || h<=0 || !c.screen().contains(point)) return {};
        Pick result;
        {
            PickState restore;
            auto* meshes=hasMeshes(c.world)?&stage():nullptr;
            result=pickVisible(c,Viewport::fit(w,h,c.width,c.height),point,meshes,canvas_,area);
        }
        checkGL("restore picking state");
        return result;
    }
    void reviewImages(const Bytes& before,const Bytes& after) override {
        textures_.reviewImages(before,after);
    }
#endif
    Bytes capture() const override { return readPng(width_,height_); }
    Json stats() const override {
        Json result={{"renderer",reinterpret_cast<const char*>(glGetString(GL_RENDERER))},
                {"version",reinterpret_cast<const char*>(glGetString(GL_VERSION))},
                {"textures",textures_.count()},{"textureBytesEstimate",textures_.bytes()},
                {"objects",liveObjects},{"glyphs",canvas_.glyphCount()}};
        if (stage_) result["stage"]=stage_->stats();
        return result;
    }
    int drawCalls() const override { return calls_; }
private:
    static bool hasMeshes(const World& world) {
        for (const auto& [id,e]:world.entities()) if (e.mesh) return true;
        return false;
    }
    Stage& stage() {
        if (!stage_) stage_=std::make_unique<Stage>(assets_,textures_);
        return *stage_;
    }
    Assets& assets_;
    Textures textures_;
    Canvas canvas_;
    std::unique_ptr<Stage> stage_;
    int width_{},height_{},calls_{};
};
} // namespace
std::unique_ptr<Graphics> createRenderer(Assets& assets) { return std::make_unique<Renderer>(assets); }
} // namespace ifscape::render
