#include "clouds.hpp"
#include "pipeline.hpp"
#include "rendering/cloud_seeds.hpp"
#include "ScreenVS.dxil.hpp"
#include "CellsCS.dxil.hpp"
#include "CloudPS.dxil.hpp"
#include "ShadowCloudPS.dxil.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render::dx12 {
namespace {
constexpr uint side = 96;
constexpr int shading = 208;
constexpr auto shadowFormat = DXGI_FORMAT_R8_UNORM;
} // namespace
Clouds::Cells::Cells(Device& d, ID3D12PipelineState* kernel) : input(d), output(d) {
    field = d.texture(ldrFormat, side, side, D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                      D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS, 1, nullptr, side);
    d.gpu->CreateShaderResourceView(field.Get(), nullptr, input.cpu());
    d.gpu->CreateUnorderedAccessView(field.Get(), nullptr, nullptr, output.cpu());
    const uint args[] = {output.id(), side};
    static const CloudSeeds seeds;
    d.cmd->SetComputeRoot32BitConstants(1, 2, args, 0);
    d.cmd->SetComputeRootShaderResourceView(2, d.put(std::span<const Vec4>(seeds.offsets)));
    d.cmd->SetPipelineState(kernel);
    d.cmd->Dispatch(side / 4, side / 4, side / 4);
    d.barrier(field.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, shaderRead);
}
void Clouds::image(std::shared_ptr<ColorSurface>& slot, int w, int h, DXGI_FORMAT format) {
    if (w > 0 && h > 0) {
        if (slot && slot->width == w && slot->height == h)
            return;
        auto next = std::make_shared<ColorSurface>(d_, w, h, format);
        d_.retire(std::move(slot));
        slot = std::move(next);
    } else if (slot) {
        d_.retire(std::move(slot));
    }
}
void Clouds::plan(SceneData& frame, const Context& c, Viewport rect) {
    frame.weather = uint4(0);
    frame.cloudMap = Vec4(0);
    if (frame.clouds.x <= 0) {
        if (field_)
            d_.retire(std::move(field_));
        image(sky_, 0, 0);
        image(sea_, 0, 0);
        image(shade_, 0, 0);
        return;
    }
    if (!field_) {
        if (!noise_)
            noise_ = compute(d_, shader(dxil_CellsCS));
        field_ = std::make_shared<Cells>(d_, noise_.Get());
    }
    if (!layer_)
        layer_ = Pass{shader(dxil_ScreenVS), shader(dxil_CloudPS), hdrFormat}.build(d_);
    const bool water = c.world.ocean && c.world.ocean->reflection > 0;
    const bool direct = frame.sunLight.w > 0 && frame.sunDir.y > .023f && c.world.environment.intensity > 0;
    const int step = std::max(2, (rect.height + 719) / 720);
    image(sky_, (rect.width + step - 1) / step, (rect.height + step - 1) / step);
    if (water)
        image(sea_, (rect.width + 2 * step - 1) / (2 * step), (rect.height + 2 * step - 1) / (2 * step));
    else
        image(sea_, 0, 0);
    image(shade_, direct ? shading : 0, shading, shadowFormat);
    if (direct && !attenuation_)
        attenuation_ = Pass{shader(dxil_ScreenVS), shader(dxil_ShadowCloudPS), shadowFormat}.build(d_);
    const float range = std::clamp(frame.lens.y, 240.f * frame.clouds.y, 3600.f * frame.clouds.y);
    const float spacing = 2 * range / shading;
    const float slope = frame.eyeTime.y / std::max(.065f, frame.sunDir.y);
    const auto centre = [&](float p, float light) { return std::round((p - slope * light) / spacing) * spacing; };
    frame.cloudMap = {centre(frame.eyeTime.x, frame.sunDir.x), centre(frame.eyeTime.z, frame.sunDir.z), range,
                      water ? c.world.ocean->height : 0.f};
    frame.weather = {field_->input.id(), sky_->view.id(), sea_ ? sea_->view.id() : 0, shade_ ? shade_->view.id() : 0};
    steps_ = 80;
    secondary_ = 40;
}
int Clouds::render(GpuAddress frame, Viewport rect) {
    if (!sky_)
        return 0;
    auto* cmd = d_.cmd.Get();
    cmd->SetGraphicsRootConstantBufferView(0, frame);
    const auto paint = [&](const ColorSurface& image, ID3D12PipelineState* pass, bool mirror, uint steps) {
        auto rtv = image.write(d_);
        d_.viewport({0, 0, image.width, image.height});
        cmd->OMSetRenderTargets(1, &rtv, false, nullptr);
        const uint args[] = {uint(mirror), steps};
        cmd->SetGraphicsRoot32BitConstants(1, 2, args, 0);
        cmd->SetPipelineState(pass);
        cmd->DrawInstanced(3, 1, 0, 0);
        image.read(d_);
    };
    if (shade_) {
        paint(*shade_, attenuation_.Get(), false, 0);
        d_.mark("cloudShadow");
    }
    paint(*sky_, layer_.Get(), false, steps_);
    if (sea_)
        paint(*sea_, layer_.Get(), true, secondary_);
    d_.viewport(rect);
    d_.mark("clouds");
    return 1 + int(bool(sea_)) + int(bool(shade_));
}
size_t Clouds::bytes() const {
    const auto area = [](const auto& p) { return p ? size_t(p->width) * p->height : 0; };
    return (field_ ? side * side * side * 4 : 0) + area(shade_) + 8 * (area(sky_) + area(sea_));
}
Json Clouds::stats() const {
    return {{"enabled", bool(sky_)},
            {"volume", field_ ? side : 0},
            {"width", sky_ ? sky_->width : 0},
            {"height", sky_ ? sky_->height : 0},
            {"shadowSize", shade_ ? shading : 0},
            {"steps", sky_ ? steps_ : 0},
            {"waterSteps", sea_ ? secondary_ : 0},
            {"bytes", bytes()}};
}
} // namespace ifscape::render::dx12
