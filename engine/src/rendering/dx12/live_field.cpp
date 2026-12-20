#include "live_field.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render::dx12 {
namespace {
constexpr size_t seedBytes = 256 * sizeof(Transport::Tap);
using Cell = std::array<int, 3>;
Cell window(const DiffuseGI& v, const Vec3& target) {
    Cell offset{};
    for (int i = 0; i < 3; ++i) {
        if (v.scroll == "fixed" || (i == 1 && v.scroll == "xz"))
            continue;
        const double center = (double(target[i]) - v.first[i]) / v.spacing[i];
        const double first = std::floor(center - .5 * (v.grid[i] - 1) + .5);
        // Bound float lattice precision and signed cell deltas before conversion.
        if (!(std::abs(first) <= 8388608.))
            throw std::runtime_error("diffuseGI target out of range for grid spacing");
        offset[i] = int(first);
    }
    return offset;
}
// Coprime coefficients for all periods up to eight. Advance one band per
// rendered simulation tick, irrespective of motion along any single axis.
uint band(uint age, const Cell& offset, uint period) {
    const int bias = (offset[0] + 11 * offset[1] + 13 * offset[2]) % int(period);
    return (int((age - 2) % period) + int(period) - bias) % int(period);
}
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
    const auto offset = window(volume, c.world.camera3d.target);
    const auto period = uint(volume.period);
    bool reset = !continuous || !age_ || context_ != &c || name_ != c.world.name || tick_ > c.frame ||
                 c.frame - tick_ > 4 || update_.anchor != volume.first || grid_.spacing != volume.spacing ||
                 grid_.counts != volume.grid || period_ != period || scroll_ != volume.scroll ||
                 (tick_ == c.frame && update_.offset != offset);
    Cell shift{};
    for (int i = 0; i < 3; ++i) {
        shift[i] = offset[i] - update_.offset[i];
        reset |= std::abs(shift[i]) >= int(volume.grid[i]);
    }
    if (!pair_ || count_ != count) {
        auto pair = std::make_shared<Pair>(d_, count);
        if (pair_)
            d_.retire(std::move(pair_));
        pair_ = std::move(pair);
    }
    if (reset || tick_ != c.frame) {
        if (reset)
            times_.fill(c.time);
        age_ = reset ? 1 : age_ + 1;
        slot_ = reset ? 0 : slot_ ^ 1;
        period_ = period;
        scroll_ = volume.scroll;
        update_.anchor = volume.first;
        update_.live = 1;
        update_.offset = offset;
        update_.shift = reset ? Cell{} : shift;
        update_.period = reset ? 1 : period;
        update_.band = reset ? 0 : band(age_, offset, period);
        phase_ = reset ? 1 : 2 + (age_ - 2) / period;
        priorOrigin_ = grid_.origin;
        double& previous = times_[(age_ - 1) % period];
        const double elapsed = std::clamp(c.time - previous, 1. / 240., .25 * period);
        previous = c.time;
        memory_ = reset || volume.response <= 0 ? 0.f : std::min(.975f, float(std::pow(.1, elapsed / volume.response)));
    }
    context_ = continuous ? &c : nullptr;
    tick_ = c.frame;
    name_ = c.world.name;
    count_ = count;
    grid_.counts = volume.grid;
    for (int i = 0; i < 3; ++i)
        grid_.origin[i] = volume.first[i] + volume.spacing[i] * float(offset[i]);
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
        transport_->project(state, bindings, last, table, D3D12_RESOURCE_STATE_COMMON, 0, patterns, 0, update_);
    else
        state.fieldOrigin = Vec4(priorOrigin_, state.fieldOrigin.w);
    state.fieldSize.w = last.view.id();
    state.fieldMix.x = 1;
    transport_->project(state, bindings, pair_->buffers[slot_], table, D3D12_RESOURCE_STATE_COMMON, phase_, patterns,
                        memory_, update_);
    d_.mark("diffuseGI");
}
uint LiveField::refreshed(uint& retained) const {
    if (age_ == 1) {
        retained = 0;
        return count_;
    }
    Cell lo{}, hi{};
    retained = 1;
    for (int i = 0; i < 3; ++i) {
        lo[i] = std::max(0, -update_.shift[i]);
        hi[i] = int(grid_.counts[i]) - std::max(0, update_.shift[i]);
        retained *= uint(hi[i] - lo[i]);
    }
    if (period_ == 1)
        return count_;
    uint updated = count_ - retained;
    for (int z = lo[2]; z < hi[2]; ++z)
        for (int y = lo[1]; y < hi[1]; ++y) {
            const uint row = uint(lo[0] + 11 * y + 13 * z) % period_;
            const uint skip = (update_.band + period_ - row) % period_;
            updated += (uint(hi[0] - lo[0]) + period_ - 1 - skip) / period_;
        }
    return updated;
}
void LiveField::stats(Json& result) const {
    auto& field = result["irradiance"];
    if (requested_)
        field["requested"] = true;
    field["live"] = active_;
    if (!active_)
        return;
    field["history"] = age_;
    uint retained{};
    const uint updated = refreshed(retained);
    field["retained"] = retained;
    field["updated"] = updated;
    field["rays"] = updated * 256 * (age_ == 1 ? 2 : 1);
    field["scroll"] = scroll_;
    field["period"] = period_;
    field["shift"] = update_.shift;
    field["offset"] = update_.offset;
    field["historyWeight"] = memory_;
    field["gpuBytes"] = field["gpuBytes"].get<size_t>() + bytes();
    field["volumes"] = field["volumes"].get<size_t>() + 1;
}
} // namespace ifscape::render::dx12
