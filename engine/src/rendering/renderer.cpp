#include "canvas.hpp"
#include "native_device.hpp"
#include "stage.hpp"
#ifdef IFSCAPE_DEV
#include "pick.hpp"
#include <tuple>
#endif
#include <algorithm>
#include <stdexcept>

namespace ifscape::render {
namespace {
class Renderer final : public Graphics {
public:
    explicit Renderer(Assets& assets) : assets_(assets),textures_(assets),canvas_(assets,textures_) {}
    ~Renderer() override { glUseProgram(0); glBindVertexArray(0); }
    void prefetch(const std::vector<MediaHint>& hints, size_t limit) override {
        std::vector<std::string> files;
        for (const auto& hint : hints) {
            auto path = textures_.warmPath(hint);
            if (!path.empty() && !assets_.cached(path))
                files.push_back(std::move(path));
        }
        assets_.prepareMedia(files, limit);
    }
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
            else if (ext==".glb" || ext==".gltf" || ext==".ibl") stage().preload(path);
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
    void draw(const Context& c, int w, int h, bool finish, FrameSample* sample, bool continuous) override {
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
        if (sample)
            timer_.finish(*sample);
        else if (finish)
            glFinish();
        checkGL("draw frame");
    }
#ifdef IFSCAPE_DEV
    Pick pick(const Context& c,Vec2 point,int w,int h,std::optional<Rect> area) override {
        if (w<=0 || h<=0 || !c.screen().contains(point)) return {};
        Pick result;
        if (!area && !c.regions().empty()) {
            const ScreenRegion* top=nullptr;
            for (const auto& [id,region] : c.regions()) {
                if (!region.bounds.contains(point)) continue;
                if (top && std::pair{region.layer,region.order}<=std::pair{top->layer,top->order}) continue;
                top=&region;
                result.id=id;
            }
            if (top) {
                result.bounds=top->bounds;
                result.region={{"layer",top->layer},{"order",top->order}};
                return result;
            }
        }
        {
            PickState restore;
            auto* meshes=needsStage(c)?&stage():nullptr;
            result=pickVisible(c,Viewport::fit(w,h,c.width,c.height),point,meshes,canvas_,area);
        }
        checkGL("restore picking state");
        if (area) {
            // Order by geometric intersection, then front-most layer and
            // submission order. Do not add these to visible pixel counts.
            struct Candidate { std::string id; double area; int layer,order; };
            std::vector<Candidate> candidates;
            for (const auto& [id,region] : c.regions()) {
                const auto r=region.bounds;
                const double x=std::min(double(r.x)+r.w,double(area->x)+area->w)-std::max(r.x,area->x);
                const double y=std::min(double(r.y)+r.h,double(area->y)+area->h)-std::max(r.y,area->y);
                if (x>0 && y>0) candidates.push_back({id,x*y,region.layer,region.order});
            }
            std::sort(candidates.begin(),candidates.end(),[](const auto& a,const auto& b) {
                return std::tie(a.area,a.layer,a.order)>std::tie(b.area,b.layer,b.order);
            });
            for (const auto& item : candidates)
                result.regionCandidates.push_back({{"id",item.id},{"area",item.area},
                                                   {"layer",item.layer},{"order",item.order}});
        }
        return result;
    }
    void reviewImages(const Bytes& before,const Bytes& after) override {
        textures_.reviewImages(before,after);
    }
#endif
    Bytes capture() const override { return readFrame(width_,height_)(); }
#ifndef IFSCAPE_RELEASE
    std::function<Bytes()> deferPng() const override { return readFrame(width_,height_); }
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
    static bool needsStage(const Context& c) {
        const auto& sky=c.world.environment;
        if (c.world.ocean || !c.trails.empty() || sky.clouds>0 || sky.stars>0 ||
            sky.moon>0 || sky.nebula>0 || sky.aurora>0 || sky.mistDensity>0 || !sky.ibl.empty()) return true;
        for (const auto& [id,e]:c.world.entities()) if (e.mesh) return true;
        return std::any_of(c.particles.begin(),c.particles.end(),[](const Particle& p) {
            return p.in3D && (p.glow>0 || !p.model.empty());
        });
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
