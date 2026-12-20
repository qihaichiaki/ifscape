#include "indirect.hpp"
#include "pipeline.hpp"
#include "PrepareCS.dxil.hpp"
#include "PlaceCS.dxil.hpp"
#include "SelectClustersCS.dxil.hpp"
#include <algorithm>
#include <bit>

namespace ifscape::render::dx12 {
namespace {
constexpr size_t stride = sizeof(D3D12_INDEX_BUFFER_VIEW) + 2 * sizeof(uint) + sizeof(D3D12_DRAW_INDEXED_ARGUMENTS);
static_assert(stride == 44);
constexpr auto readable = D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT | D3D12_RESOURCE_STATE_COPY_SOURCE;
} // namespace
Indirect::Indirect(Device& d)
    : d_(d), prepare_(compute(d, shader(dxil_PrepareCS))), place_(compute(d, shader(dxil_PlaceCS))) {
    D3D12_INDIRECT_ARGUMENT_DESC args[3]{};
    args[0].Type = D3D12_INDIRECT_ARGUMENT_TYPE_INDEX_BUFFER_VIEW;
    args[1].Type = D3D12_INDIRECT_ARGUMENT_TYPE_CONSTANT;
    args[1].Constant = {1, 0, 2};
    args[2].Type = D3D12_INDIRECT_ARGUMENT_TYPE_DRAW_INDEXED;
    D3D12_COMMAND_SIGNATURE_DESC sig{UINT(stride), 3, args, 0};
    check(d.gpu->CreateCommandSignature(&sig, d.root.Get(), IID_PPV_ARGS(&signature_)), "indexed draw signature");
    for (auto& result : results_)
        result.cpu = d.buffer(sizeof(Counts), D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_FLAG_NONE,
                              D3D12_HEAP_TYPE_READBACK);
}
void Indirect::capacity(size_t commands, size_t visible) {
    if (lists_ && lists_->commandBytes >= commands && lists_->visibleBytes >= visible)
        return;
    auto list = std::make_shared<Lists>();
    list->commandBytes = std::bit_ceil(std::max<size_t>(commands, 65536));
    list->visibleBytes = std::bit_ceil(std::max<size_t>(visible, 65536));
    list->commands =
        d_.buffer(list->commandBytes, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    list->visible =
        d_.buffer(list->visibleBytes, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    d_.retire(std::move(lists_));
    lists_ = std::move(list);
}
void Indirect::build(const Scene& scene, GpuAddress frame, GpuAddress draws, DepthChain depth) {
    const auto n = UINT(scene.draws.size());
    static_assert(sizeof(Counts) == 32 && offsetof(Counts, clusterDraws) == 24);
    clusterBase_ = n;
    clusterLimit_ = scene.clusterCommands;
    capacity(sizeof(Counts) + stride * (size_t(n) + clusterLimit_), scene.slots * size_t(8));
    auto* cmd = d_.cmd.Get();
    auto* output = lists_->commands.Get();
    auto* remap = lists_->visible.Get();
    const auto zeros = d_.upload(sizeof(Counts), 16);
    std::memset(zeros.data, 0, sizeof(Counts));
    // The two buffers decay to COMMON at each submission boundary.
    // The first copy promotes the command list to COPY_DEST.
    cmd->CopyBufferRegion(output, 0, zeros.buffer, zeros.offset, sizeof(Counts));
    d_.barrier(output, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    if (n) {
        // Picking uses an independent projection and never inherits the
        // display camera's occlusion state.
        const uint dimensions[] = {depth.pitch, depth.rows, uint(scene.clusterJobs.size()),
                                   std::bit_cast<uint>(scene.clusterPixels), clusterLimit_};
        cmd->SetComputeRoot32BitConstants(1, 5, dimensions, 0);
        cmd->SetComputeRootShaderResourceView(4, depth.address ? depth.address : draws);
        cmd->SetComputeRootConstantBufferView(0, frame);
        cmd->SetComputeRootShaderResourceView(2, draws);
        cmd->SetComputeRootUnorderedAccessView(10, output->GetGPUVirtualAddress());
        cmd->SetPipelineState(prepare_.Get());
        const uint groups = (n + 63) / 64;
        cmd->Dispatch(std::min(groups, 65535u), (groups + 65534) / 65535, 1);
        if (!scene.jobs.empty()) {
            d_.uav(output);
            d_.barrier(remap, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
            cmd->SetComputeRootUnorderedAccessView(11, remap->GetGPUVirtualAddress());
            cmd->SetComputeRootShaderResourceView(3, d_.put(scene.jobs));
            cmd->SetPipelineState(place_.Get());
            const uint groupsPlaced = uint(scene.jobs.size());
            cmd->Dispatch(std::min(groupsPlaced, 65535u), (groupsPlaced + 65534) / 65535, 1);
            d_.barrier(remap, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
        }
        if (clusterLimit_) {
            if (!clusters_)
                clusters_ = compute(d_, shader(dxil_SelectClustersCS));
            d_.uav(output);
            cmd->SetComputeRootShaderResourceView(5, d_.put(scene.clusterJobs));
            cmd->SetPipelineState(clusters_.Get());
            const auto jobs = uint(scene.clusterJobs.size());
            cmd->Dispatch(std::min(jobs, 65535u), (jobs + 65534) / 65535, 1);
        }
    }
    d_.barrier(output, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, readable);
    // The readback is telemetry only. Reuse a slot only after its GPU write
    // has finished. A stalled readback must never stall display.
    auto& ticket = results_[cursor_];
    if (!ticket.ready || d_.completed(ticket.ready)) {
        cmd->CopyBufferRegion(ticket.cpu.Get(), 0, output, 0, sizeof(Counts));
        ticket.ready = d_.nextSignal();
        cursor_ = (cursor_ + 1) % inFlight;
    }
}
int Indirect::execute(uint first, uint count) {
    if (!count)
        return 0;
    d_.cmd->ExecuteIndirect(signature_.Get(), count, lists_->commands.Get(), sizeof(Counts) + stride * first, nullptr,
                            0);
    if (first || !clusterLimit_)
        return 1;
    d_.cmd->ExecuteIndirect(signature_.Get(), clusterLimit_, lists_->commands.Get(),
                            sizeof(Counts) + stride * clusterBase_, lists_->commands.Get(),
                            offsetof(Counts, clusterDraws));
    return 2;
}
std::optional<Indirect::Counts> Indirect::counts(uint64_t since) const {
    const Result* newest = nullptr;
    for (auto& row : results_)
        if (row.ready >= since && d_.completed(row.ready) && (!newest || newest->ready < row.ready))
            newest = &row;
    if (!newest)
        return std::nullopt;
    D3D12_RANGE range{0, sizeof(Counts)}, empty{};
    void* ptr{};
    check(newest->cpu->Map(0, &range, &ptr), "visibility telemetry");
    Counts counts{};
    std::memcpy(&counts, ptr, sizeof(counts));
    newest->cpu->Unmap(0, &empty);
    return counts;
}
std::optional<uint> Indirect::savedSince(uint64_t fence) const {
    if (auto result = counts(fence))
        return result->saved;
    return std::nullopt;
}
void Indirect::stats(Json& stats) const {
    if (!lists_)
        return;
    stats["indirectBytes"] = lists_->commandBytes + lists_->visibleBytes;
    const auto latest = counts(1);
    if (!latest)
        return;
    const auto& counts = *latest;
    stats["visibleDraws"] = counts.draws;
    stats["visible"] = counts.objects;
    stats["placements"] = counts.placements;
    stats["triangles"] = counts.triangles;
    stats["occluded"] = counts.occluded;
    stats["occludedTriangles"] = counts.saved;
    stats["clusterDraws"] = counts.clusterDraws;
    stats["clusterTriangles"] = counts.clusterTriangles;
}
} // namespace ifscape::render::dx12
