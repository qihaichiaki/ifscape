#include "live_field.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render::dx12 {
namespace {
constexpr size_t seedBytes = 256 * sizeof(Transport::Tap);
}
LiveField::Pair::Pair(Device& d, size_t count) : buffers{FieldBuffer(d, count), FieldBuffer(d, count)} {
    size_t bytes = patterns * seedBytes;
    seeds = d.buffer(bytes, D3D12_RESOURCE_STATE_COMMON);
    const auto block = d.upload(bytes);
    for (uint i = 0; i < patterns; ++i) {
        const auto table = Transport::quadrature(1, i);
        std::memcpy(block.data + i * seedBytes, table.data(), seedBytes);
    }
    d.cmd->CopyBufferRegion(seeds.Get(), 0, block.buffer, block.offset, bytes);
    d.barrier(seeds.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead);
}
size_t LiveField::bytes() const {
    return pair_ ? 2 * pair_->buffers[0].bytes + patterns * seedBytes : 0;
}
bool LiveField::plan(const Context& c, SceneData& state, bool continuous) {
    const auto& env = c.world.environment;
    requested_ = env.diffuseGI.has_value();
    active_ = requested_ && env.irradianceBlend > 0;
    if (!active_) {
        age_ = 0;
        if (pair_)
            d_.retire(std::move(pair_));
        return false;
    }
    if (!d_.rays)
        throw std::runtime_error("diffuseGI requires DXR Tier 1.1");
    if (!transport_)
        transport_ = std::make_unique<Transport>(d_);
    const auto& volume = *env.diffuseGI;
    const auto count = uint(volume.samples());
    const bool reset = !continuous || !age_ || context_ != &c || name_ != c.world.name || tick_ > c.frame ||
                       c.frame - tick_ > 4 || grid_.origin != volume.first || grid_.spacing != volume.spacing ||
                       grid_.counts != volume.grid;
    if (!pair_ || count_ != count) {
        auto pair = std::make_shared<Pair>(d_, count);
        if (pair_)
            d_.retire(std::move(pair_));
        pair_ = std::move(pair);
    }
    if (reset || tick_ != c.frame) {
        const double dt = std::clamp(c.time - time_, 1. / 240., .25);
        age_ = reset ? 1 : age_ + 1;
        slot_ = reset ? 0 : slot_ ^ 1;
        memory_ = reset || volume.response <= 0 ? 0.f : std::min(.975f, float(std::pow(.1, dt / volume.response)));
    }
    context_ = continuous ? &c : nullptr;
    tick_ = c.frame;
    time_ = c.time;
    name_ = c.world.name;
    count_ = count;
    grid_.counts = volume.grid;
    grid_.origin = volume.first;
    grid_.spacing = volume.spacing;
    Transport::configure(state, grid_, env.irradianceBias);
    state.fieldSize.w = pair_->buffers[slot_].view.id();
    state.fieldMix = Vec4(env.irradianceBlend, env.irradianceIntensity, 0, 0);
    return true;
}
void LiveField::render(SceneData state, const TransportBindings& bindings) {
    if (!bindings.acceleration)
        state.counts.w = 0;
    auto& last = pair_->buffers[slot_ ^ 1];
    const auto table = pair_->seeds->GetGPUVirtualAddress();
    // Accumulate actual radiance in world space. Exposure, artist blend,
    // and intensity belong to the receiver and must not amplify feedback.
    state.fieldMix = Vec4(0, 1, 1, 1.5f / 16);
    if (age_ == 1)
        transport_->project(state, bindings, last, table, D3D12_RESOURCE_STATE_COMMON, 0, patterns);
    state.fieldSize.w = last.view.id();
    state.fieldMix.x = 1;
    transport_->project(state, bindings, pair_->buffers[slot_], table, D3D12_RESOURCE_STATE_COMMON, age_, patterns,
                        memory_);
    d_.mark("diffuseGI");
}
void LiveField::stats(Json& result) const {
    auto& field = result["irradiance"];
    if (requested_)
        field["requested"] = true;
    field["live"] = active_;
    if (!active_)
        return;
    field["history"] = age_;
    field["rays"] = count_ * 256 * (age_ == 1 ? 2 : 1);
    field["historyWeight"] = memory_;
    field["gpuBytes"] = field["gpuBytes"].get<size_t>() + bytes();
    field["volumes"] = field["volumes"].get<size_t>() + 1;
}
} // namespace ifscape::render::dx12
