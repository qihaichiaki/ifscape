#include "device.hpp"
#include "overlay.hpp"
#include "stage.hpp"
#include "rendering/frame_data.hpp"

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
class Renderer final : public Graphics {
    Device& d_;
    Assets& assets_;
    Images images_;
    Overlay overlay_;
    std::unique_ptr<Stage> stage_;
    std::shared_ptr<Output> target_;
    int calls_{};
    size_t uploaded_{};
    Stage& stage() {
        if (!stage_)
            stage_ = std::make_unique<Stage>(d_, assets_, images_);
        return *stage_;
    }
    std::function<Bytes()> snapshot() const {
        if (!target_)
            throw std::runtime_error("D3D12 capture before frame submission");
        return encodeFrame(d_.pixels(*target_), target_->width, target_->height);
    }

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
            else if (ext == ".glb" || ext == ".gltf" || ext == ".instances" || ext == ".ibl" || ext == ".look")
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
    }
    void trim(const Assets::Names& keep) override {
        if (stage_)
            stage_->scene.trim(keep);
        images_.trim(keep);
    }
    void draw(const Context& c, int w, int h, bool finish, FrameSample* sample, bool continuous) override {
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
        const bool three = needsStage(c);
        calls_ = three ? stage().render(c, viewport, w, h, color, continuous) : 0;
        calls_ += overlay_.draw(c, color, three ? stage_->depth() : CpuView{});
        d_.barrier(target_->image.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE);
        d_.mark("canvas");
        frame.finish(finish);
        uploaded_ = d_.lastUpload();
        d_.latest = target_.get();
    }
    Bytes capture() const override { return snapshot()(); }
#ifndef IFSCAPE_RELEASE
    std::function<Bytes()> deferPng() const override { return snapshot(); }
#endif
#ifdef IFSCAPE_DEV
    void reviewImages(const Bytes& before, const Bytes& after) override {
        CommandBatch upload(d_);
        images_.review(before, after);
        upload.finish();
    }
#endif
    Json stats() const override {
        Json result = {{"renderer", d_.adapter},    {"version", "Direct3D 12 / SM 6.6"},
                       {"device", d_.capabilities}, {"glyphs", overlay_.glyphs()},
                       {"uploadBytes", uploaded_},  {"freeDescriptors", d_.available()}};
        images_.stats(result);
        if (stage_)
            result["stage"] = stage_->stats();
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
