#include "particle_field.hpp"
#include "pipeline.hpp"
#include "EmitCS.dxil.hpp"
#include "RankCS.dxil.hpp"
#include "ScanCS.dxil.hpp"
#include "ScatterCS.dxil.hpp"
#include <algorithm>
#include <bit>
#include <cmath>
#include <stdexcept>

namespace ifscape::render::dx12 {
namespace {
constexpr uint maxSlots = 1u << 20;
constexpr uint header = 16 + 8 * 16 * 4;
constexpr State indirect = D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT | D3D12_RESOURCE_STATE_COPY_SOURCE;
constexpr State writable = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
static_assert(sizeof(ParticleLayer) == 16 * 16 && sizeof(Billboard) == 80);

// All time boundaries are evaluated on the host in double precision.
// Only relative ages within a single lifetime reach the shader. Removing
// the oldest birth must never renumber the surviving particles.
struct Births {
    uint burst{}, flow{}, newest{};
    float age{}, period{}, burstAge{};
    Births(const ParticleField3D& p, double now) {
        const double ticks = now * 60.;
        const double t = (std::abs(ticks - std::round(ticks)) < 1e-6 ? std::round(ticks) / 60. : now) - p.start;
        if (t < -1e-10)
            return;
        if (t < p.life) {
            burst = uint(p.burst);
            burstAge = float(std::max(0., t));
        }
        if (p.rate <= 0 || (p.duration > 0 && t >= double(p.duration) + p.life))
            return;
        const double r = p.rate;
        const auto step = [&](double time) {
            const auto n = time * r;
            const auto integer = std::round(n);
            return int64_t(std::abs(n - integer) < 1e-8 ? integer : std::floor(n));
        };
        auto last = step(t), first = step(t - p.life) + 1;
        if (p.duration > 0)
            last = std::min(last, int64_t(std::ceil(r * p.duration)) - 1);
        if (!p.prewarm)
            first = std::max<int64_t>(0, first);
        if (last < first)
            return;
        flow = uint(last - first + 1);
        newest = uint(last);
        age = float(std::max(0., t - double(last) / r));
        period = flow > 1 ? float(1 / r) : 0.f;
    }
};
uint seedFor(std::string_view id, std::string_view name, int seed, uint world) {
    if (seed)
        return uint(seed);
    uint h = world ^ 2166136261u;
    for (const auto key : {id, name}) {
        for (const unsigned char c : key)
            h = (h ^ c) * 16777619u;
        h *= 16777619u;
    }
    return h;
}
} // namespace

void ParticleStream::gather(const Context& c, Images& images, uint immediate, bool enabled, Presentation& display) {
    layers_.clear();
    dropped_ = 0;
    candidates_ = immediate_ = immediate;
    if (enabled)
        for (const auto& [id, e] : c.world.entities()) {
            if (!e.visible || e.particles3d.empty())
                continue;
            const auto m = display.object(e.instance, e.parent.empty() ? e.matrix() : c.world.matrix(id));
            const auto size = std::cbrt(std::abs(glm::determinant(glm::mat3(m))));
            if (!(size > 0))
                continue;
            const auto row = glm::transpose(m);
            for (const auto& [name, p] : e.particles3d) {
                const Births births(p, display.time);
                const uint count = births.burst + births.flow;
                if (!count)
                    continue;
                const uint admitted = std::min(count, maxSlots - candidates_);
                dropped_ += count - admitted;
                if (!admitted)
                    continue;
                uint view = 0;
                if (!p.texture.empty()) {
                    auto image = images.get(p.texture);
                    if (image->width < p.columns || image->height < p.rows)
                        throw std::runtime_error(p.texture + ": particle field sheet is larger than the image");
                    view = image->id();
                }
                auto& data = layers_.emplace_back();
                data.rowX = row[0];
                data.rowY = row[1];
                data.rowZ = row[2];
                data.box = Vec4(p.box * .5f, p.speed);
                data.velocity = Vec4(p.velocity, p.drag);
                data.variation = Vec4(p.variation, glm::radians(360.f * p.frequency));
                data.gravity = Vec4(p.acceleration, p.stretch);
                data.sway = Vec4(p.sway, size);
                data.color = p.color;
                data.endColor = p.endColor;
                data.size = {p.size, p.endSize, p.sizeSpread, p.lifeSpread};
                data.time = {births.age, births.period, p.life, births.burstAge};
                data.spin = {glm::radians(p.rotation), glm::radians(p.spin), p.glow, p.softDistance};
                data.fade = {p.fadeIn, p.fadeOut, p.randomRotation ? glm::radians(360.f) : 0.f, p.frameRate};
                data.range = {candidates_, births.burst, births.newest, seedFor(id, name, p.seed, uint(c.seed))};
                data.sheet = {view, uint(p.columns), uint(p.rows), uint(p.frames ? p.frames : p.columns * p.rows)};
                candidates_ += admitted;
            }
        }
    if (!active() && buffers_)
        d_.retire(std::move(buffers_));
}
void ParticleStream::prepare() {
    spawn_ = compute(d_, shader(dxil_EmitCS));
    rank_ = compute(d_, shader(dxil_RankCS));
    scan_ = compute(d_, shader(dxil_ScanCS));
    scatter_ = compute(d_, shader(dxil_ScatterCS));
    D3D12_INDIRECT_ARGUMENT_DESC args{};
    args.Type = D3D12_INDIRECT_ARGUMENT_TYPE_DRAW;
    D3D12_COMMAND_SIGNATURE_DESC signature{sizeof(D3D12_DRAW_ARGUMENTS), 1, &args, 0};
    check(d_.gpu->CreateCommandSignature(&signature, nullptr, IID_PPV_ARGS(&draw_)), "draw particle stream");
    for (auto& ticket : counters_)
        ticket.readback =
            d_.buffer(4, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_FLAG_NONE, D3D12_HEAP_TYPE_READBACK);
}
void ParticleStream::allocate() {
    const uint cap = std::bit_ceil(std::max(1024u, candidates_));
    if (buffers_ && buffers_->capacity >= cap && buffers_->capacity <= 4 * cap)
        return;
    auto next = std::make_shared<Buffers>();
    next->capacity = cap;
    const auto buffer = [&](size_t bytes) {
        next->bytes += bytes;
        return d_.buffer(bytes, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    };
    next->billboards = buffer(cap * sizeof(Billboard));
    for (auto& key : next->keys)
        key = buffer(cap * 8);
    next->scratch = buffer(header + 16 * 4 * (cap / 256));
    if (buffers_)
        d_.retire(std::move(buffers_));
    buffers_ = std::move(next);
}
void ParticleStream::build(GpuAddress frame, GpuAddress cpu, Vec3 forward) {
    if (!draw_)
        prepare();
    allocate();
    auto& frameData = *buffers_;
    auto* scratch = frameData.scratch.Get();
    auto* sprites = frameData.billboards.Get();
    auto* cmd = d_.cmd.Get();
    const uint groups = (candidates_ + 255) / 256;
    const auto initial = d_.upload(header, 16);
    std::memset(initial.data, 0, header);
    const uint vertices = 6;
    std::memcpy(initial.data, &vertices, sizeof(vertices));
    cmd->CopyBufferRegion(scratch, 0, initial.buffer, initial.offset, header);
    d_.barrier(scratch, D3D12_RESOURCE_STATE_COPY_DEST, writable);
    const uint size[] = {candidates_, immediate_, uint(layers_.size()), groups};
    const Vec4 camera(forward, 0);
    cmd->SetComputeRootConstantBufferView(0, frame);
    cmd->SetComputeRoot32BitConstants(1, 4, size, 0);
    cmd->SetComputeRoot32BitConstants(1, 4, &camera, 4);
    cmd->SetComputeRootShaderResourceView(7, d_.put(layers_));
    cmd->SetComputeRootShaderResourceView(9, cpu);
    const auto a = frameData.keys[0]->GetGPUVirtualAddress();
    const auto b = frameData.keys[1]->GetGPUVirtualAddress();
    cmd->SetComputeRootUnorderedAccessView(10, a);
    cmd->SetComputeRootUnorderedAccessView(12, sprites->GetGPUVirtualAddress());
    cmd->SetComputeRootUnorderedAccessView(13, scratch->GetGPUVirtualAddress());
    cmd->SetPipelineState(spawn_.Get());
    cmd->Dispatch(groups, 1, 1);
    d_.uav(nullptr);
    d_.mark("particles");
    for (uint pass = 0; pass < 8; ++pass) {
        cmd->SetComputeRoot32BitConstant(1, pass * 4, 8);
        cmd->SetComputeRootUnorderedAccessView(10, pass % 2 ? b : a);
        cmd->SetComputeRootUnorderedAccessView(11, pass % 2 ? a : b);
        cmd->SetPipelineState(rank_.Get());
        cmd->Dispatch(groups, 1, 1);
        d_.uav(nullptr);
        cmd->SetPipelineState(scan_.Get());
        cmd->Dispatch(16, 1, 1);
        d_.uav(scratch);
        cmd->SetPipelineState(scatter_.Get());
        cmd->Dispatch(groups, 1, 1);
        if (pass != 7)
            d_.uav(nullptr);
    }
    d_.barrier(frameData.keys[0].Get(), writable, shaderRead);
    d_.barrier(sprites, writable, shaderRead);
    d_.barrier(scratch, writable, indirect);
    auto& ticket = counters_[cursor_];
    if (!ticket.fence || d_.completed(ticket.fence)) {
        cmd->CopyBufferRegion(ticket.readback.Get(), 0, scratch, 4, 4);
        ticket.fence = d_.nextSignal();
        ticket.candidates = candidates_;
        cursor_ = (cursor_ + 1) % inFlight;
    }
    d_.mark("particleSort");
}
void ParticleStream::draw() {
    auto* cmd = d_.cmd.Get();
    cmd->SetGraphicsRootShaderResourceView(8, buffers_->keys[0]->GetGPUVirtualAddress());
    cmd->SetGraphicsRootShaderResourceView(9, buffers_->billboards->GetGPUVirtualAddress());
    cmd->ExecuteIndirect(draw_.Get(), 1, buffers_->scratch.Get(), 0, nullptr, 0);
}
void ParticleStream::describe(Json& result) const {
    const auto bytes = layers_.size() * sizeof(ParticleLayer);
    result["uploadBytes"] = result["uploadBytes"].get<size_t>() + bytes + (active() ? header : 0);
    result["layers"] = layers_.size();
    result["fieldCandidates"] = candidates_ - immediate_;
    result["dropped"] = dropped_;
    result["particleBytes"] = buffers_ ? buffers_->bytes : 0;
    if (!active())
        return;
    const Counter* latest = nullptr;
    for (const auto& t : counters_)
        if (t.fence && d_.completed(t.fence) && (!latest || t.fence > latest->fence))
            latest = &t;
    if (!latest)
        return;
    D3D12_RANGE range{0, 4}, empty{};
    void* ptr{};
    check(latest->readback->Map(0, &range, &ptr), "read particle count");
    uint visible;
    std::memcpy(&visible, ptr, 4);
    latest->readback->Unmap(0, &empty);
    result["sortedVisible"] = visible;
    result["sortedCandidates"] = latest->candidates;
}
} // namespace ifscape::render::dx12
