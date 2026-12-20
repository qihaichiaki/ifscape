#include "ambient.hpp"
#include "pipeline.hpp"
#include "MeshVS.dxil.hpp"
#include "MotionVS.dxil.hpp"
#include "NormalsPS.dxil.hpp"
#include "ScreenVS.dxil.hpp"
#include "AmbientPS.dxil.hpp"
#include "SmoothPS.dxil.hpp"

namespace ifscape::render::dx12 {
namespace {
constexpr auto normalFormat = DXGI_FORMAT_R8G8B8A8_UNORM;
constexpr auto scalar = DXGI_FORMAT_R8_UNORM;
} // namespace
Ambient::Surfaces::Surfaces(Device& d, int w, int h)
    : normals(d, w, h, normalFormat), mask(d, w, h, scalar), scratch(d, w, h, scalar) {
}
void Ambient::plan(SceneData& frame, bool enabled, int w, int h, uint depth) {
    if (!enabled) {
        frame.contact = uint4(0);
        samples_ = 0;
        if (buffers_)
            d_.retire(std::move(buffers_));
        return;
    }
    if (!trace_) {
        auto normals = shader(dxil_NormalsPS);
        surface_ = Pass{shader(dxil_MeshVS), normals, normalFormat, Blend::Opaque, Depth::ReverseWrite}.build(d_);
        motion_ = Pass{shader(dxil_MotionVS), normals, normalFormat, Blend::Opaque, Depth::ReverseWrite}.build(d_);
        auto screen = shader(dxil_ScreenVS);
        smooth_ = Pass{screen, shader(dxil_SmoothPS), scalar}.build(d_);
        trace_ = Pass{screen, shader(dxil_AmbientPS), scalar}.build(d_);
    }
    if (!buffers_ || buffers_->mask.width != w || buffers_->mask.height != h) {
        auto next = std::make_shared<Surfaces>(d_, w, h);
        d_.retire(std::move(buffers_));
        buffers_ = std::move(next);
    }
    const auto& b = *buffers_;
    frame.contact = {depth, b.normals.view.id(), b.mask.view.id(), b.scratch.view.id()};
    samples_ = frame.previousWind.w > 1 ? 2 : 10;
}
void Ambient::bind(CpuView depth, bool temporal) {
    auto* cmd = d_.cmd.Get();
    const auto surface = buffers_->normals.write(d_);
    constexpr float clear[4]{};
    cmd->ClearRenderTargetView(surface, clear, 0, nullptr);
    cmd->OMSetRenderTargets(1, &surface, false, &depth);
    cmd->SetPipelineState(temporal ? motion_.Get() : surface_.Get());
}
void Ambient::shade(ID3D12Resource* depth) {
    auto& b = *buffers_;
    auto* cmd = d_.cmd.Get();
    b.normals.read(d_);
    d_.barrier(depth, D3D12_RESOURCE_STATE_DEPTH_WRITE, shaderRead);
    const auto draw = [&](ColorSurface& image) {
        auto dst = image.write(d_);
        cmd->OMSetRenderTargets(1, &dst, false, nullptr);
        cmd->DrawInstanced(3, 1, 0, 0);
        image.read(d_);
    };
    cmd->SetPipelineState(trace_.Get());
    draw(b.mask);
    d_.mark("ambientRays");
    cmd->SetPipelineState(smooth_.Get());
    cmd->SetGraphicsRoot32BitConstant(1, 0, 0);
    draw(b.scratch);
    cmd->SetGraphicsRoot32BitConstant(1, 1, 0);
    draw(b.mask);
    d_.barrier(depth, shaderRead, D3D12_RESOURCE_STATE_DEPTH_WRITE);
    d_.mark("ambientFilter");
}
size_t Ambient::bytes() const {
    return buffers_ ? size_t(buffers_->mask.width) * buffers_->mask.height * 6 : 0;
}
Json Ambient::stats() const {
    return {{"enabled", active()},
            {"method", "dxr"},
            {"surfaceDraws", int(active())},
            {"targetBytes", bytes()},
            {"raysPerPixel", samples_}};
}
} // namespace ifscape::render::dx12
