#include "post.hpp"
#include "pipeline.hpp"
#include "ScreenVS.dxil.hpp"
#include "ResolvePS.dxil.hpp"
#include "DownPS.dxil.hpp"
#include "UpPS.dxil.hpp"
#include "PresentPS.dxil.hpp"
#include "ScatterPS.dxil.hpp"
#include "RayScatterPS.dxil.hpp"
#include <algorithm>

namespace ifscape::render::dx12 {
namespace {
constexpr auto glowFormat = DXGI_FORMAT_R11G11B10_FLOAT;
constexpr auto gradedFormat = DXGI_FORMAT_R10G10B10A2_UNORM;
} // namespace
Post::Post(Device& d) : d_(d), meter_(d), lens(d) {
    const auto vs = shader(dxil_ScreenVS), ps = shader(dxil_ResolvePS);
    down_ = Pass{vs, shader(dxil_DownPS), glowFormat}.build(d);
    up_ = Pass{vs, shader(dxil_UpPS), glowFormat, Blend::Add}.build(d);
    grade_ = Pass{vs, ps, ldrFormat}.build(d);
    filter_ = Pass{vs, ps, gradedFormat}.build(d);
    present_ = Pass{vs, shader(dxil_PresentPS), ldrFormat}.build(d);
}
ColorSurface& Post::resize(std::shared_ptr<ColorSurface>& surface, int w, int h, DXGI_FORMAT format) {
    if (!surface || surface->width != w || surface->height != h) {
        auto next = std::make_shared<ColorSurface>(d_, w, h, format);
        d_.retire(std::move(surface));
        surface = std::move(next);
    }
    return *surface;
}
uint Post::glow(Viewport v, uint hdr, uint reconstructed, uint meter) {
    auto* cmd = d_.cmd.Get();
    auto draw = [&](const ColorSurface& out, uint source, uint first) {
        const auto rtv = out.write(d_);
        d_.viewport({0, 0, out.width, out.height});
        cmd->OMSetRenderTargets(1, &rtv, false, nullptr);
        const uint args[] = {source, first, first ? reconstructed : 0, meter};
        cmd->SetGraphicsRoot32BitConstants(1, 4, args, 0);
        cmd->DrawInstanced(3, 1, 0, 0);
        out.read(d_);
        ++calls_;
    };
    int w = v.width, h = v.height;
    cmd->SetPipelineState(down_.Get());
    for (uint i = 0; i < levels; ++i) {
        w = std::max(1, (w + 1) / 2);
        h = std::max(1, (h + 1) / 2);
        const auto& out = resize(bloom_[i], w, h, glowFormat);
        draw(out, hdr, i == 0);
        hdr = out.view.id();
    }
    cmd->SetPipelineState(up_.Get());
    for (uint i = levels - 1; i > 0; --i)
        draw(*bloom_[i - 1], bloom_[i]->view.id(), 0);
    d_.mark("bloom");
    return bloom_[0]->view.id();
}
int Post::render(const Context& c, Viewport v, Viewport display, uint hdr, uint z, uint reconstructed, CpuView target,
                 const SceneData& frame, GpuAddress tlas, bool continuous) {
    const auto& env = c.world.environment;
    auto* cmd = d_.cmd.Get();
    calls_ = 0;
    const uint meter = meter_.record(c, v, hdr, reconstructed, continuous);
    uint bloom = 0;
    if (env.bloom > 0)
        bloom = glow(v, hdr, reconstructed, meter);
    else if (bloom_[0])
        for (auto& image : bloom_)
            d_.retire(std::move(image));
    PostData data{};
    data.hdr = hdr;
    data.glow = bloom;
    data.depth = z;
    data.reconstructed = reconstructed;
    data.meter = meter;
    if (scattering(frame, tlas)) {
        // Sorted particle draws also use t6, as a buffer of sort keys.
        // Rebind the actual scene before issuing any inline ray query.
        const bool traced = tlas != 0;
        if (traced)
            cmd->SetGraphicsRootShaderResourceView(8, tlas);
        auto& ps = traced ? shadowScatter_ : scatter_;
        if (!ps)
            ps = Pass{shader(dxil_ScreenVS), traced ? shader(dxil_RayScatterPS) : shader(dxil_ScatterPS), hdrFormat}
                     .build(d_);
        auto& image = resize(medium_, frame.rayBudget.z, frame.rayBudget.w, hdrFormat);
        const auto rtv = image.write(d_);
        d_.viewport({0, 0, image.width, image.height});
        cmd->OMSetRenderTargets(1, &rtv, false, nullptr);
        passOptions(d_, data);
        cmd->SetPipelineState(ps.Get());
        cmd->DrawInstanced(3, 1, 0, 0);
        ++calls_;
        image.read(d_);
        data.volume = image.view.id();
        d_.mark("scattering");
    } else if (medium_)
        d_.retire(std::move(medium_));
    if (lens.active()) {
        lens.resolve(data);
        calls_ += 3;
    }
    const bool filter = frame.previousWind.w > 0 ? env.temporalSharpness > 0 : env.fxaa;
    if (!filter && display_)
        d_.retire(std::move(display_));
    const auto output = filter ? resize(display_, display.width, display.height, gradedFormat).write(d_) : target;
    d_.viewport(filter ? Viewport{0, 0, display.width, display.height} : display);
    cmd->OMSetRenderTargets(1, &output, false, nullptr);
    passOptions(d_, data);
    cmd->SetPipelineState(filter ? filter_.Get() : grade_.Get());
    cmd->DrawInstanced(3, 1, 0, 0);
    ++calls_;
    d_.mark("grading");
    if (filter) {
        display_->read(d_);
        d_.viewport(display);
        cmd->OMSetRenderTargets(1, &target, false, nullptr);
        cmd->SetGraphicsRoot32BitConstant(1, display_->view.id(), 0);
        cmd->SetPipelineState(present_.Get());
        cmd->DrawInstanced(3, 1, 0, 0);
        ++calls_;
        d_.mark("displayFilter");
    }
    return calls_;
}
size_t Post::bytes() const {
    size_t total = display_ ? size_t(display_->width) * display_->height * 4 : 0;
    if (medium_)
        total += size_t(medium_->width) * medium_->height * 8;
    for (const auto& image : bloom_)
        if (image)
            total += size_t(image->width) * image->height * 4;
    return total + lens.bytes() + meter_.bytes();
}
Json Post::stats() const {
    return {{"bloomLevels", bloom_[0] ? levels : 0},
            {"scattering", bool(medium_)},
            {"scatteringWidth", medium_ ? medium_->width : 0},
            {"scatteringHeight", medium_ ? medium_->height : 0},
            {"lens", lens.stats()},
            {"meter", meter_.stats()},
            {"displayFilter", bool(display_)},
            {"targetBytes", bytes()},
            {"passes", calls_}};
}
} // namespace ifscape::render::dx12
