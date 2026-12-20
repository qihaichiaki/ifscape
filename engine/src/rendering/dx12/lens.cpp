#include "lens.hpp"
#include "pipeline.hpp"
#include "ScreenVS.dxil.hpp"
#include "MeshVS.dxil.hpp"
#include "FocusPS.dxil.hpp"
#include "SplitPS.dxil.hpp"
#include "SupportPS.dxil.hpp"
#include "DiscsPS.dxil.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render::dx12 {
namespace {
constexpr auto supportFormat = DXGI_FORMAT_R16_FLOAT;
constexpr auto glassFormat = DXGI_FORMAT_R32_FLOAT;
} // namespace
Lens::Buffers::Buffers(Device& d, int w, int h, int tile)
    : split(d, w, h), blur(d, w, h), widest(d, (w + tile - 1) / tile, (h + tile - 1) / tile, supportFormat) {
}
bool Lens::begin(Viewport v, int width, int height, const Camera3D& camera, bool glass) {
    if (camera.ortho || camera.aperture <= 0) {
        if (buffers_)
            d_.retire(std::move(buffers_));
        if (glass_)
            d_.retire(std::move(glass_));
        return false;
    }
    if (!split_) {
        auto pair = [&](D3D12_SHADER_BYTECODE ps) {
            Pass pass{shader(dxil_ScreenVS), ps, hdrFormat};
            pass.second = hdrFormat;
            return pass.build(d_);
        };
        split_ = pair(shader(dxil_SplitPS));
        blur_ = pair(shader(dxil_DiscsPS));
        support_ = Pass{shader(dxil_ScreenVS), shader(dxil_SupportPS), supportFormat}.build(d_);
    }
    radius_ = std::clamp(.026f * v.height, 2.f, 28.f);
    const auto tile = int(std::ceil(radius_ * .5f)) + 1;
    const int w = (v.width + 1) / 2, h = (v.height + 1) / 2;
    if (!buffers_ || buffers_->split.front.width != w || buffers_->split.front.height != h || span_ != tile) {
        auto next = std::make_shared<Buffers>(d_, w, h, tile);
        d_.retire(std::move(buffers_));
        buffers_ = std::move(next);
        span_ = tile;
    }
    const float halfHeight = std::tan(.5f * glm::radians(camera.fov));
    reach_ = .00025f * camera.aperture * float(v.height) / (halfHeight * radius_);
    const float focus = camera.focusDistance();
    invNear_ = 1 / std::max(camera.nearPlane, focus - camera.focusRadius);
    invFar_ = 1 / std::max(camera.nearPlane, focus + camera.focusRadius);
    if (!glass) {
        if (glass_)
            d_.retire(std::move(glass_));
        return false;
    }
    if (!focus_)
        focus_ = Pass{shader(dxil_MeshVS), shader(dxil_FocusPS), glassFormat, Blend::Max, Depth::ReverseRead}.build(d_);
    if (!glass_ || glass_->width != width || glass_->height != height) {
        auto next = std::make_shared<ColorSurface>(d_, width, height, glassFormat);
        d_.retire(std::move(glass_));
        glass_ = std::move(next);
    }
    return true;
}
CpuView Lens::glass(CpuView z) {
    // Max reduction over reverse Z is independent of transparent sort order.
    const auto rtv = glass_->write(d_);
    constexpr float clear[4] = {};
    d_.cmd->ClearRenderTargetView(rtv, clear, 0, nullptr);
    d_.cmd->OMSetRenderTargets(1, &rtv, false, &z);
    d_.cmd->SetPipelineState(focus_.Get());
    return rtv;
}
void Lens::resolve(PostData& data) {
    auto& b = *buffers_;
    auto* cmd = d_.cmd.Get();
    data.radius = radius_;
    data.span = uint(span_);
    data.reach = reach_;
    data.invFocusNear = invNear_;
    data.invFocusFar = invFar_;
    data.glass = glass_ ? glass_->view.id() : 0;
    auto draw = [&](const ColorSurface& image, const ColorSurface* second, ID3D12PipelineState* pass) {
        const CpuView out[] = {image.write(d_), second ? second->write(d_) : CpuView{}};
        d_.viewport({0, 0, image.width, image.height});
        cmd->OMSetRenderTargets(second ? 2 : 1, out, false, nullptr);
        passOptions(d_, data);
        cmd->SetPipelineState(pass);
        cmd->DrawInstanced(3, 1, 0, 0);
        image.read(d_);
        if (second)
            second->read(d_);
    };
    draw(b.split.front, &b.split.back, split_.Get());
    data.foreground = b.split.front.view.id();
    data.background = b.split.back.view.id();
    draw(b.widest, nullptr, support_.Get());
    data.support = b.widest.view.id();
    draw(b.blur.front, &b.blur.back, blur_.Get());
    data.foreground = b.blur.front.view.id();
    data.background = b.blur.back.view.id();
    d_.mark("depthOfField");
}
size_t Lens::bytes() const {
    if (!buffers_)
        return 0;
    const auto& b = *buffers_;
    return size_t(b.split.front.width) * b.split.front.height * 32 + size_t(b.widest.width) * b.widest.height * 2 +
           (glass_ ? size_t(glass_->width) * glass_->height * 4 : 0);
}
Json Lens::stats() const {
    return {{"enabled", active()},
            {"transparentDepth", bool(glass_)},
            {"maxRadius", active() ? radius_ : 0},
            {"targetBytes", bytes()}};
}
} // namespace ifscape::render::dx12
