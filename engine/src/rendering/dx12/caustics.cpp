#include "caustics.hpp"
#include "pipeline.hpp"
#include "ClearFluxCS.dxil.hpp"
#include "PhotonsCS.dxil.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render::dx12 {
void Caustics::plan(const Environment& env, Scene& scene, bool tracing) {
    auto& state = scene.state;
    requested_ = env.caustics.has_value();
    const auto enabled = requested_ && tracing && env.caustics->blend > 0 && state.transmitted.w &&
                         state.sunLight.w > 0 && env.intensity > 0 &&
                         std::any_of(scene.draws.begin(), scene.draws.begin() + scene.opaque, [](const DrawData& draw) {
                             return (draw.flags.y & (CastShadow | Transmissive)) == (CastShadow | Transmissive);
                         });
    if (!enabled) {
        if (table_)
            d_.retire(std::move(table_));
        return;
    }
    const auto& region = *env.caustics;
    region.validate();
    if (!clear_)
        clear_ = compute(d_, shader(dxil_ClearFluxCS));
    if (!trace_)
        trace_ = compute(d_, shader(dxil_PhotonsCS));
    const auto side = uint(region.resolution);
    const uint capacity = side * side * 2;
    if (!table_ || side_ != side) {
        auto next = std::make_shared<TransportBuffer>(d_, size_t(capacity) * 16 + 4);
        d_.retire(std::move(table_));
        table_ = std::move(next);
    }
    side_ = side;
    spacing_ = 4.f * region.radius / side;
    state.focusRegion = Vec4(region.center, region.radius);
    state.photons = uint4(table_->view.id(), capacity - 1, side, uint(std::lround(region.blend * 65535)));
}
void Caustics::render(GpuAddress frame, const TransportBindings& scene) {
    if (!table_)
        return;
    auto* cmd = d_.cmd.Get();
    auto* table = table_->data.Get();
    d_.barrier(table, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    cmd->SetComputeRootConstantBufferView(0, frame);
    cmd->SetComputeRootUnorderedAccessView(10, table->GetGPUVirtualAddress());
    cmd->SetPipelineState(clear_.Get());
    cmd->Dispatch(side_ / 16, side_ / 8, 1);
    d_.uav(table);
    scene.bind(d_);
    cmd->SetPipelineState(trace_.Get());
    cmd->Dispatch(side_ / 8, side_ / 8, 1);
    d_.barrier(table, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, shaderRead);
    d_.mark("caustics");
}
Json Caustics::stats() const {
    Json result = {{"requested", requested_}, {"enabled", bool(table_)}, {"targetBytes", bytes()}};
    if (table_)
        result.update({{"source", "sun"}, {"resolution", side_}, {"rays", side_ * side_}, {"spacing", spacing_}});
    return result;
}
} // namespace ifscape::render::dx12
