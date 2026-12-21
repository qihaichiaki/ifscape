#include "device.hpp"
#include "overlay.hpp"
#include "stage.hpp"
#include "rendering/frame_data.hpp"
#ifdef IFSCAPE_DEV
#include "picking.hpp"
#include "rendering/pick_common.hpp"
#endif

namespace ifscape::render::dx12 {
namespace {
constexpr D3D12_CLEAR_VALUE clear{ldrFormat, {.017f, .024f, .038f, 1}};
struct Output : Display {
    Heap rtv;
    Output(Device& d, int w, int h) {
        width = w;
        height = h;
        image = d.texture(ldrFormat, w, h, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET, 1,
                          &clear);
        rtv.init(d.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1);
        d.gpu->CreateRenderTargetView(image.Get(), nullptr, rtv.cpu(0));
    }
};
class Renderer final : public FrameRenderer {
    Device& d_;
    Assets& assets_;
    Images images_;
    Overlay overlay_;
    std::unique_ptr<Stage> stage_;
#ifdef IFSCAPE_DEV
    std::unique_ptr<Picking> picking_;
#endif
    std::shared_ptr<Output> target_;
    int calls_{};
    size_t uploaded_{};
    bool drewStage_{};
    Stage& stage() {
        if (!stage_)
            stage_ = std::make_unique<Stage>(d_, assets_, images_);
        return *stage_;
    }
    std::pair<int, int> frameSize() const override {
        return target_ ? std::pair{target_->width, target_->height} : std::pair{0, 0};
    }
    void copyPixels(std::span<uint8_t> target) const override { d_.pixels(*target_, target); }

  public:
    Renderer(Device& d, Assets& assets) : d_(d), assets_(assets), images_(d, assets), overlay_(d, assets, images_) {
        ++d_.clients;
    }
    ~Renderer() override {
        if (d_.latest == target_.get())
            d_.latest = nullptr;
        try {
            d_.idle();
        } catch (...) {
        }
        --d_.clients;
    }
    void prepare(const Context& c, const Json& preload) override {
        images_.pixelArt = c.pixelArt;
        CommandBatch upload(d_);
        for (const auto& item : preload) {
            const auto name = item.get<std::string>();
            const auto ext = assetExtension(name);
            if (ext == ".png" || ext == ".jpg" || ext == ".jpeg")
                images_.get(name);
            else if (ext == ".glb" || ext == ".gltf" || ext == ".instances" || ext == ".ibl" || ext == ".look" ||
                     ext == ".irradiance")
                stage().scene.preload(name);
        }
        if (needsStage(c))
            stage().scene.prepare(c.world);
        for (const auto& [id, e] : c.world.entities())
            if (e.sprite)
                images_.get(e.sprite->texture);
        for (const auto& particle : c.particles)
            if (particle.model.empty())
                images_.get(particle.texture);
        for (const auto& cmd : c.ui.commands())
            if (cmd.kind == UI::Command::Image)
                images_.get(cmd.content);
        upload.finish();
        d_.releasePreloadPages();
    }
    void trim(const Assets::Names& keep) override {
        if (stage_)
            stage_->trim(keep);
        images_.trim(keep);
    }
    void prefetch(const std::vector<MediaHint>& hints, size_t limit) override { images_.prefetch(hints, limit); }
#ifndef IFSCAPE_RELEASE
    Bytes probe(const Context& c, const Json& settings, Json& report) override {
        return stage().probe(c, settings, report);
    }
#endif
    bool supportsSubframes() const override { return true; }
    void retainPrevious(const Context& c) override {
        if (drewStage_)
            stage_->scene.retainPrevious(c);
    }
    void draw(const Context& c, int w, int h, bool finish, FrameSample* sample, bool continuous,
              float fraction) override {
        if (w < 1 || h < 1)
            return;
        CommandBatch frame(d_, sample);
        if (!target_ || target_->width != w || target_->height != h) {
            auto next = std::make_shared<Output>(d_, w, h);
            if (target_ && d_.latest == target_.get())
                d_.latest = nullptr;
            d_.retire(std::move(target_));
            target_ = std::move(next);
        }
        const auto color = target_->rtv.cpu(0);
        d_.barrier(target_->image.Get(), D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_RENDER_TARGET);
        d_.cmd->ClearRenderTargetView(color, clear.Color, 0, nullptr);
        const auto viewport = Viewport::fit(w, h, c.width, c.height);
        d_.viewport(viewport);
        d_.mark("clear");
        const bool three =
            c.world.environment.atmosphere || needsStage(c) ||
            std::any_of(c.world.entities().begin(), c.world.entities().end(),
                        [](const auto& row) { return row.second.visible && !row.second.particles3d.empty(); }) ||
            std::any_of(c.particles.begin(), c.particles.end(), [](const Particle& p) { return p.in3D; });
        calls_ = three ? stage().render(c, viewport, w, h, color, continuous, fraction) : 0;
        if (stage_ && (!three || !stage_->activeRays()))
            stage_->collect();
        calls_ += overlay_.draw(c, color);
        d_.barrier(target_->image.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE);
        d_.mark("canvas");
        if (continuous && images_.pump(three ? stage_->activeRays() : nullptr))
            d_.mark("streamUpload");
        frame.finish(finish);
        drewStage_ = three;
        uploaded_ = d_.lastUpload();
        d_.latest = target_.get();
    }
#ifdef IFSCAPE_DEV
    void surfaceCapture(const Context& c, SurfacePoints pixels, const std::function<void()>& submit,
                        const SurfaceSink& sink) override {
        stage().analyze(c, pixels, submit, sink);
    }
    Pick pick(const Context& c, Vec2 point, int w, int h, std::optional<Rect> area) override {
        return resolvePick(c, point, w, h, area, [&](Viewport viewport) {
            CommandBatch batch(d_);
            if (!picking_)
                picking_ = std::make_unique<Picking>(d_);
            auto* scene = needsStage(c) ? &stage().scene : nullptr;
            return picking_->run(batch, c, viewport, point, area, scene, overlay_.pickList());
        });
    }
    void reviewImages(const Bytes& before, const Bytes& after) override {
        CommandBatch upload(d_);
        images_.review(before, after);
        upload.finish();
    }
    void describeField(Json& result) override {
        if (stage_ && drewStage_)
            stage_->describeField(result);
    }
#endif
    Json stats() const override {
        Json result = {{"renderer", d_.adapter},    {"version", "Direct3D 12 / SM 6.6"},
                       {"device", d_.capabilities}, {"glyphs", overlay_.glyphs()},
                       {"uploadBytes", uploaded_},  {"freeDescriptors", d_.available()}};
        images_.stats(result);
        d_.describeMemory(result);
#ifdef IFSCAPE_DEV
        result["previewReadbackBytes"] = d_.readbackBytes();
        if (picking_)
            result["picking"] = picking_->stats();
#endif
        if (stage_ && drewStage_)
            result["stage"] = stage_->stats();
        else if (stage_)
            result["stage"] = stage_->scene.inventory();
        return result;
    }
    int drawCalls() const override { return calls_; }
};
} // namespace
std::unique_ptr<Graphics> Device::renderer(Assets& assets) {
    CommandBatch upload(*this);
    auto result = std::make_unique<Renderer>(*this, assets);
    upload.finish();
    return result;
}
} // namespace ifscape::render::dx12
