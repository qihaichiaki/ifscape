#include "shutter.hpp"
#include "pipeline.hpp"
#include "ScreenVS.dxil.hpp"
#include "TileVelocityCS.dxil.hpp"
#include "ShutterPS.dxil.hpp"
#include <algorithm>
#include <bit>

namespace ifscape::render::dx12 {
Shutter::Tiles::Tiles(Device& d, int x, int y) : view(d), w(x), h(y) {
    buffer =
        d.buffer(size_t(x) * y * sizeof(Vec4), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    D3D12_SHADER_RESOURCE_VIEW_DESC desc{};
    desc.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
    desc.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    desc.Buffer.NumElements = uint(w * h);
    desc.Buffer.StructureByteStride = sizeof(Vec4);
    d.gpu->CreateShaderResourceView(buffer.Get(), &desc, view.cpu());
}
void Shutter::plan(float degrees, float step, int width, int height, bool scratch) {
    angle_ = degrees;
    step_ = step;
    enabled_ = angle_ > 0 && step > 1e-4f;
    radius_ = enabled_ ? std::min(32u, uint(std::max(1, height / 16))) : 0u;
    if (!degrees) {
        d_.retire(std::move(tiles_));
        d_.retire(std::move(scratch_));
        return;
    }
    if (!enabled_)
        return;
    if (!filter_) {
        reduce_ = compute(d_, shader(dxil_TileVelocityCS));
        filter_ = Pass{shader(dxil_ScreenVS), shader(dxil_ShutterPS)}.build(d_);
    }
    const int w = (width + 31) / 32, h = (height + 31) / 32;
    if (!tiles_ || tiles_->w != w || tiles_->h != h) {
        auto next = std::make_shared<Tiles>(d_, w, h);
        d_.retire(std::move(tiles_));
        tiles_ = std::move(next);
    }
    if (scratch_ && (!scratch || scratch_->width != width || scratch_->height != height))
        d_.retire(std::move(scratch_));
    if (scratch && !scratch_)
        scratch_ = std::make_shared<ColorSurface>(d_, width, height);
}
void Shutter::render(GpuAddress frame, uint color, uint velocity, bool scaled, CpuView target) {
    auto* cmd = d_.cmd.Get();
    const auto& t = *tiles_;
    const uint args[] = {color,     velocity,    t.view.id(),
                         uint(t.w), uint(t.h),   std::bit_cast<uint>(angle_ / (720.f * step_)),
                         radius_,   uint(scaled)};
    cmd->SetComputeRootConstantBufferView(0, frame);
    cmd->SetComputeRoot32BitConstants(1, 8, args, 0);
    d_.barrier(t.buffer.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    cmd->SetComputeRootUnorderedAccessView(10, t.buffer->GetGPUVirtualAddress());
    cmd->SetPipelineState(reduce_.Get());
    cmd->Dispatch(t.w, t.h, 1);
    d_.barrier(t.buffer.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
    const bool temporary = !target.ptr;
    if (temporary)
        target = scratch_->write(d_);
    cmd->OMSetRenderTargets(1, &target, false, nullptr);
    cmd->SetGraphicsRoot32BitConstants(1, 8, args, 0);
    cmd->SetPipelineState(filter_.Get());
    cmd->DrawInstanced(3, 1, 0, 0);
    if (temporary)
        scratch_->read(d_);
    d_.barrier(t.buffer.Get(), D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_COMMON);
    d_.mark("shutter");
}
void Shutter::copyBack(ID3D12Resource* output) {
    d_.barrier(scratch_->image.Get(), shaderRead, D3D12_RESOURCE_STATE_COPY_SOURCE);
    d_.barrier(output, shaderRead, D3D12_RESOURCE_STATE_COPY_DEST);
    d_.cmd->CopyResource(output, scratch_->image.Get());
    d_.barrier(output, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_RENDER_TARGET);
    d_.barrier(scratch_->image.Get(), D3D12_RESOURCE_STATE_COPY_SOURCE, shaderRead);
}
size_t Shutter::bytes() const {
    return (tiles_ ? size_t(tiles_->w) * tiles_->h * 16 : 0) +
           (scratch_ ? size_t(scratch_->width) * scratch_->height * 8 : 0);
}
Json Shutter::stats() const {
    return {
        {"angle", angle_}, {"active", enabled_}, {"interval", step_}, {"maxRadius", radius_}, {"targetBytes", bytes()}};
}
} // namespace ifscape::render::dx12
