#include "light_grid.hpp"
#include "pipeline.hpp"
#include "MarkLightsCS.dxil.hpp"
#include <bit>
#include <stdexcept>

namespace ifscape::render::dx12 {
namespace {
uint rows(const SceneData& data) {
    return data.lightGrid.x + data.lightGrid.y + DepthBands + 1 +
           (data.reflected.x || data.reflected.w ? 3 * WorldBands : 0);
}
} // namespace
LightGrid::Masks::Masks(Device& d, size_t n) : view(d), capacity(std::bit_ceil(std::max<size_t>(n, 65536))) {
    bits = d.buffer(capacity, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    D3D12_SHADER_RESOURCE_VIEW_DESC desc{};
    desc.Format = DXGI_FORMAT_R32_TYPELESS;
    desc.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
    desc.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    desc.Buffer.NumElements = UINT(capacity / 4);
    desc.Buffer.Flags = D3D12_BUFFER_SRV_FLAG_RAW;
    d.gpu->CreateShaderResourceView(bits.Get(), &desc, view.cpu());
}
LightGrid::LightGrid(Device& d) : d_(d), mark_(compute(d, shader(dxil_MarkLightsCS))) {
}
void LightGrid::plan(SceneData& frame) {
    const auto n = frame.counts.z;
    if (n > 65535u * 64u)
        throw std::runtime_error("D3D12 light count exceeds the compute grid limit");
    auto& grid = frame.lightGrid;
    grid = {(uint(frame.screen.x) + TileSpan - 1) / TileSpan, (uint(frame.screen.y) + TileSpan - 1) / TileSpan,
            (n + 31) / 32, 0};
    if (n <= 8)
        return;
    const size_t bytes = size_t(rows(frame)) * grid.z * 4;
    if (!masks_ || masks_->capacity < bytes) {
        auto next = std::make_shared<Masks>(d_, bytes);
        d_.retire(std::move(masks_));
        masks_ = std::move(next);
    }
    grid.w = masks_->view.id();
}
void LightGrid::build(const SceneData& data, GpuAddress frame, GpuAddress lights) {
    const auto grid = data.lightGrid;
    if (!grid.w)
        return;
    auto* cmd = d_.cmd.Get();
    auto* masks = masks_->bits.Get();
    d_.barrier(masks, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    cmd->SetComputeRootConstantBufferView(0, frame);
    cmd->SetComputeRootShaderResourceView(6, lights);
    cmd->SetComputeRootUnorderedAccessView(10, masks->GetGPUVirtualAddress());
    cmd->SetPipelineState(mark_.Get());
    cmd->Dispatch((grid.z + 1) / 2, rows(data), 1);
    d_.barrier(masks, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, shaderRead);
    d_.mark("lightGrid");
}
Json LightGrid::stats(const SceneData& data) const {
    const auto g = data.lightGrid;
    return {{"method", g.w ? "axes" : "direct"},
            {"columns", g.x},
            {"rows", g.y},
            {"depth", DepthBands},
            {"words", g.z},
            {"reflectedBands", g.w && (data.reflected.x || data.reflected.w) ? WorldBands : 0},
            {"bytes", g.w ? size_t(rows(data)) * g.z * 4 : 0},
            {"capacity", masks_ ? masks_->capacity : 0}};
}
} // namespace ifscape::render::dx12
