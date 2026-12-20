#include "reflections.hpp"
#include "pipeline.hpp"
#include "MeshVS.dxil.hpp"
#include "MotionVS.dxil.hpp"
#include "ReflectionsPS.dxil.hpp"
#include "ScreenVS.dxil.hpp"
#include "ReflectionFilterPS.dxil.hpp"
#include <stdexcept>

namespace ifscape::render::dx12 {
void Reflections::plan(Scene& scene, int w, int h) {
    auto& frame = scene.state;
    mirrors_ = 0;
    bool lit = false;
    for (uint i = 0; i < scene.opaque; ++i) {
        const auto& item = scene.draws[i];
        if (item.flags.y & Unlit)
            continue;
        lit = true;
        if (item.properties.w > 0)
            ++mirrors_;
    }
    requested_ = frame.reflection.x > 0 || mirrors_ > 0;
    if (!requested_ || !lit) {
        if (targets_)
            d_.retire(std::move(targets_));
        return;
    }
    if (!d_.rays)
        throw std::runtime_error("D3D12 reflections require DXR Tier 1.1");
    if (!regular_) {
        Pass p{shader(dxil_MeshVS), shader(dxil_ReflectionsPS), hdrFormat, Blend::Opaque, Depth::Equal};
        p.second = hdrFormat;
        regular_ = p.build(d_);
        p.vertex = shader(dxil_MotionVS);
        moving_ = p.build(d_);
        filter_ = Pass{shader(dxil_ScreenVS), shader(dxil_ReflectionFilterPS), hdrFormat}.build(d_);
    }
    if (!targets_ || targets_->receiver.width != w || targets_->receiver.height != h) {
        auto next = std::make_shared<Targets>(d_, w, h);
        d_.retire(std::move(targets_));
        targets_ = std::move(next);
    }
    frame.reflected = {targets_->radiance.view.id(), targets_->receiver.view.id(), targets_->line.view.id(), 0};
}
void Reflections::bind(CpuView depth, bool temporal) {
    auto* cmd = d_.cmd.Get();
    CpuView views[] = {targets_->radiance.write(d_), targets_->receiver.write(d_)};
    constexpr float clear[4]{};
    for (auto view : views)
        cmd->ClearRenderTargetView(view, clear, 0, nullptr);
    cmd->OMSetRenderTargets(2, views, false, &depth);
    cmd->SetPipelineState(temporal ? moving_.Get() : regular_.Get());
}
void Reflections::finish() {
    targets_->radiance.read(d_);
    targets_->receiver.read(d_);
    d_.mark("reflectionTrace");
    auto* cmd = d_.cmd.Get();
    const auto dst = targets_->line.write(d_);
    cmd->OMSetRenderTargets(1, &dst, false, nullptr);
    cmd->SetPipelineState(filter_.Get());
    cmd->DrawInstanced(3, 1, 0, 0);
    targets_->line.read(d_);
    d_.mark("reflectionFilter");
}
size_t Reflections::bytes() const {
    return targets_ ? size_t(targets_->receiver.width) * targets_->receiver.height * 24 : 0;
}
Json Reflections::stats() const {
    return {{"method", "dxr"},      {"enabled", active()},         {"requested", requested_},
            {"supported", d_.rays}, {"materialMirrors", mirrors_}, {"targetBytes", bytes()}};
}
} // namespace ifscape::render::dx12
