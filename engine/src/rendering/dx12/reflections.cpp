#include "reflections.hpp"
#include "pipeline.hpp"
#include "MeshVS.dxil.hpp"
#include "MotionVS.dxil.hpp"
#include "ReflectionsPS.dxil.hpp"
#include "SolidReflectionsPS.dxil.hpp"
#include "ScreenVS.dxil.hpp"
#include "ReflectionFilterPS.dxil.hpp"
#include "RefractionsPS.dxil.hpp"
#include "RefractionFilterPS.dxil.hpp"
#include <stdexcept>

namespace ifscape::render::dx12 {
void SpecularPass::plan(Scene& scene, int w, int h) {
    auto& frame = scene.state;
    mirrors_ = 0;
    bool lit = transmit_;
    for (uint i = 0; !transmit_ && i < scene.opaque; ++i) {
        const auto& item = scene.draws[i];
        if (item.flags.y & Unlit)
            continue;
        lit = true;
        if (item.properties.w > 0)
            ++mirrors_;
    }
    requested_ = transmit_ ? frame.transmitted.w > 0 : frame.reflection.x > 0 || mirrors_ > 0;
    if (!requested_ || !lit) {
        if (targets_)
            d_.retire(std::move(targets_));
        return;
    }
    if (!d_.rays)
        throw std::runtime_error("D3D12 reflections and refraction require DXR Tier 1.1");
    glass_ = frame.transmitted.w > 0;
    if (!filter_) {
        const auto filter = transmit_ ? shader(dxil_RefractionFilterPS) : shader(dxil_ReflectionFilterPS);
        filter_ = Pass{shader(dxil_ScreenVS), filter, hdrFormat}.build(d_);
    }
    if (!targets_ || targets_->receiver.width != w || targets_->receiver.height != h) {
        auto next = std::make_shared<Targets>(d_, w, h);
        d_.retire(std::move(targets_));
        targets_ = std::move(next);
    }
    auto& ids = transmit_ ? frame.transmitted : frame.reflected;
    ids = {targets_->radiance.view.id(), targets_->receiver.view.id(), targets_->line.view.id(), ids.w};
}
void SpecularPass::bind(CpuView depth, bool temporal) {
    auto& pipeline = trace_[glass_][temporal];
    if (!pipeline) {
        const auto vs = temporal ? shader(dxil_MotionVS) : shader(dxil_MeshVS);
        const auto ps = transmit_ ? shader(dxil_RefractionsPS)
                        : glass_  ? shader(dxil_ReflectionsPS)
                                  : shader(dxil_SolidReflectionsPS);
        Pass p{vs, ps, hdrFormat, Blend::Opaque, Depth::Equal};
        p.second = hdrFormat;
        pipeline = p.build(d_);
    }
    auto* cmd = d_.cmd.Get();
    CpuView views[] = {targets_->radiance.write(d_), targets_->receiver.write(d_)};
    constexpr float clear[4]{};
    for (auto view : views)
        cmd->ClearRenderTargetView(view, clear, 0, nullptr);
    cmd->OMSetRenderTargets(2, views, false, &depth);
    cmd->SetPipelineState(pipeline.Get());
}
void SpecularPass::finish() {
    targets_->radiance.read(d_);
    targets_->receiver.read(d_);
    d_.mark(transmit_ ? "refractionTrace" : "reflectionTrace");
    auto* cmd = d_.cmd.Get();
    const auto dst = targets_->line.write(d_);
    cmd->OMSetRenderTargets(1, &dst, false, nullptr);
    cmd->SetPipelineState(filter_.Get());
    cmd->DrawInstanced(3, 1, 0, 0);
    targets_->line.read(d_);
    d_.mark(transmit_ ? "refractionFilter" : "reflectionFilter");
}
size_t SpecularPass::bytes() const {
    return targets_ ? size_t(targets_->receiver.width) * targets_->receiver.height * 24 : 0;
}
Json SpecularPass::stats() const {
    if (transmit_)
        return {{"method", "dxr"}, {"enabled", active()}, {"targetBytes", bytes()}};
    return {{"method", "dxr"},      {"enabled", active()},         {"requested", requested_},
            {"supported", d_.rays}, {"materialMirrors", mirrors_}, {"targetBytes", bytes()}};
}
} // namespace ifscape::render::dx12
