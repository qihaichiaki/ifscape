#include "meter.hpp"
#include "pipeline.hpp"
#include "rendering/camera_history.hpp"
#include "HistogramCS.dxil.hpp"
#include "AdaptCS.dxil.hpp"
#include <algorithm>
#include <bit>

namespace ifscape::render::dx12 {
Meter::StateBuffer::StateBuffer(Device& d) : view(d) {
    // The first CopyBufferRegion promotes this default-heap buffer to COPY_DEST.
    buffer = d.buffer(length, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    auto clear = d.upload(length, 16);
    std::memset(clear.data, 0, length);
    d.cmd->CopyBufferRegion(buffer.Get(), 0, clear.buffer, clear.offset, length);
    D3D12_SHADER_RESOURCE_VIEW_DESC desc{};
    desc.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
    desc.Format = DXGI_FORMAT_R32_TYPELESS;
    desc.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    desc.Buffer.NumElements = uint(header / 4);
    desc.Buffer.Flags = D3D12_BUFFER_SRV_FLAG_RAW;
    d.gpu->CreateShaderResourceView(buffer.Get(), &desc, view.cpu());
#ifdef IFSCAPE_DEV
    readings =
        d.buffer(inFlight * header, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_FLAG_NONE, D3D12_HEAP_TYPE_READBACK);
#endif
}
uint Meter::record(const Context& c, Viewport v, uint hdr, uint reconstructed, bool continuous) {
    const auto& env = c.world.environment;
    if (!env.autoExposure) {
        d_.retire(std::move(state_));
        context_ = nullptr;
        return 0;
    }
    const auto& x = *env.autoExposure;
    const auto& camera = c.world.camera3d;
    const bool first = !state_;
    if (!histogram_) {
        histogram_ = compute(d_, shader(dxil_HistogramCS));
        adapt_ = compute(d_, shader(dxil_AdaptCS));
    }
    if (first)
        state_ = std::make_shared<StateBuffer>(d_);
    auto& state = *state_;
    const bool cut = first || !continuous || context_ != &c || c.frame < tick_ || c.frame - tick_ > 30 ||
                     cameraHistory::cut(camera_, camera);
    const bool advance = cut || tick_ != c.frame;
    // Repeating a capture on the same tick recomputes from the same old
    // exposure, even on the first image of a new camera.
    if (advance) {
        reset_ = cut;
        seconds_ = cut ? 0.f : float(c.frame - tick_) * dt;
    }
    context_ = continuous ? &c : nullptr;
    camera_ = camera;
    tick_ = c.frame;
    const uint w = uint(std::min(512, v.width)), h = uint(std::min(512, v.height));
    samples_ = w * h;
    const auto bits = [](float f) { return std::bit_cast<uint>(f); };
    const uint args[] = {hdr,
                         reconstructed,
                         uint(v.x),
                         uint(v.y),
                         uint(v.width),
                         uint(v.height),
                         w,
                         h,
                         bits(x.low),
                         bits(x.high),
                         bits(x.center),
                         bits(x.minEV),
                         bits(x.maxEV),
                         bits(seconds_),
                         bits(x.toLight),
                         bits(x.toDark),
                         uint(reset_),
                         uint(advance)};
    auto* cmd = d_.cmd.Get();
    auto* resource = state.buffer.Get();
    d_.barrier(resource, first ? D3D12_RESOURCE_STATE_COPY_DEST : D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE,
               D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    cmd->SetComputeRoot32BitConstants(1, uint(std::size(args)), args, 0);
    cmd->SetComputeRootUnorderedAccessView(10, resource->GetGPUVirtualAddress());
    cmd->SetPipelineState(histogram_.Get());
    cmd->Dispatch((w + 15) / 16, (h + 15) / 16, 1);
    d_.uav(resource);
    cmd->SetPipelineState(adapt_.Get());
    cmd->Dispatch(1, 1, 1);
#ifdef IFSCAPE_DEV
    const auto fence = d_.nextSignal(), slot = fence % inFlight;
    state.reports[slot] = {fence, tick_};
    d_.barrier(resource, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE);
    cmd->CopyBufferRegion(state.readings.Get(), slot * header, resource, 0, header);
    d_.barrier(resource, D3D12_RESOURCE_STATE_COPY_SOURCE, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
#else
    d_.barrier(resource, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE);
#endif
    d_.mark("meter");
    return state.view.id();
}
Json Meter::stats() const {
    if (!state_)
        return {{"enabled", false}};
    Json data = {
        {"enabled", true}, {"samples", samples_}, {"reset", reset_}, {"interval", seconds_}, {"targetBytes", bytes()}};
#ifdef IFSCAPE_DEV
    StateBuffer::Report latest;
    for (auto report : state_->reports)
        if (report.fence > latest.fence && d_.completed(report.fence))
            latest = report;
    if (latest.fence) {
        const size_t offset = header * (latest.fence % inFlight);
        const D3D12_RANGE range{offset, offset + header}, empty{};
        void* ptr = nullptr;
        check(state_->readings->Map(0, &range, &ptr), "read exposure");
        float values[4];
        std::memcpy(values, static_cast<uint8_t*>(ptr) + offset, header);
        state_->readings->Unmap(0, &empty);
        data.update({{"frame", latest.tick}, {"ev", values[1]}, {"targetEV", values[2]}, {"luminance", values[3]}});
    }
#endif
    return data;
}
} // namespace ifscape::render::dx12
