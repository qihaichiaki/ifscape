#include "occlusion.hpp"
#include "pipeline.hpp"
#include "rendering/camera_history.hpp"
#include "PyramidCS.dxil.hpp"
#include "CoarseCS.dxil.hpp"
#include <algorithm>

namespace ifscape::render::dx12 {
Occlusion::Pyramid::Pyramid(Device& d, uint w, uint h) : pitch(w), rows(h) {
    const size_t base = size_t(w) * h;
    // Sum of the seven levels, inclusive of the 1/4096 tail.
    bytes = (base * 4 - base / 4096) / 3 * sizeof(float);
    buffer = d.buffer(bytes, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
}
bool Occlusion::select(const Scene& scene) {
    const auto& frame = scene.state;
    const Mat4 rows = glm::transpose(frame.vp);
    const auto rx = glm::abs(Vec3(rows[0])), ry = glm::abs(Vec3(rows[1]));
    for (uint i = 0; i < scene.opaque; ++i) {
        const auto& m = scene.draws[i];
        // A batch has no single useful silhouette. Its placements are
        // tested individually downstream instead.
        if (m.flags.w || (m.flags.y & Clustered) || m.geometry.w > 98304)
            continue;
        const Vec4 center = m.object * Vec4(m.center, 1);
        const Vec3 radius = glm::abs(Vec3(m.object[0])) * m.halfBox.x + glm::abs(Vec3(m.object[1])) * m.halfBox.y +
                            glm::abs(Vec3(m.object[2])) * m.halfBox.z + Vec3(m.halfBox.w);
        const float w = std::max(.001f, glm::dot(rows[3], center));
        const float area = std::min(1.f, glm::dot(rx, radius) / w) * std::min(1.f, glm::dot(ry, radius) / w);
        if (area < .015f)
            continue;
        if (std::any_of(std::begin(frame.planes), std::end(frame.planes),
                        [&](const Vec4& p) { return glm::dot(p, center) + glm::dot(glm::abs(Vec3(p)), radius) < 0; }))
            continue;
        candidates_.push_back({i, area / (2048.f + m.geometry.w)});
    }
    const size_t limit = std::min<size_t>(candidates_.size(), 96);
    std::partial_sort(candidates_.begin(), candidates_.begin() + limit, candidates_.end(),
                      [](Candidate a, Candidate b) {
                          return a.priority > b.priority || (a.priority == b.priority && a.draw < b.draw);
                      });
    size_t kept = 0;
    for (size_t i = 0; i < limit; ++i) {
        auto item = candidates_[i];
        uint triangles = scene.draws[item.draw].geometry.w / 3;
        if (triangles_ + triangles > 65536)
            continue;
        candidates_[kept++] = item;
        triangles_ += triangles;
    }
    candidates_.resize(kept);
    return kept != 0;
}
void Occlusion::render(const Scene& scene, Coverage& coverage, Targets& target, bool temporal) {
    auto* cmd = d_.cmd.Get();
    auto z = target.depthTarget();
    cmd->ClearDepthStencilView(z, D3D12_CLEAR_FLAG_DEPTH, 0, 0, 0, nullptr);
    cmd->OMSetRenderTargets(0, nullptr, false, &z);
    cmd->SetPipelineState(coverage.depth(target.samples, temporal));
    for (auto candidate : candidates_) {
        const auto& draw = scene.draws[candidate.draw];
        const auto& i = draw.indexView;
        const D3D12_INDEX_BUFFER_VIEW view{uint64_t(i.x) | (uint64_t(i.y) << 32), i.z, DXGI_FORMAT(i.w)};
        cmd->IASetIndexBuffer(&view);
        cmd->SetGraphicsRoot32BitConstant(1, candidate.draw, 0);
        cmd->DrawIndexedInstanced(draw.geometry.w, 1, 0, 0, 0);
        ++submissions_;
    }
    cmd->OMSetRenderTargets(0, nullptr, false, nullptr);
    d_.barrier(target.depth.Get(), D3D12_RESOURCE_STATE_DEPTH_WRITE, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
}
bool Occlusion::scheduled(const Context& c, const Indirect& indirect, bool continuous) {
    const auto& camera = c.world.camera3d;
    // Feedback may only skip the optimisation. It is never allowed to
    // reject a draw: delayed data always falls back to visible geometry.
    if (!continuous || context_ != &c || c.frame < tick_ || c.frame - tick_ > 3 ||
        cameraHistory::cut(camera_, camera)) {
        resume_ = probe_ = pending_ = 0;
    } else if (c.frame != tick_ && pending_) {
        if (auto saved = indirect.savedSince(pending_)) {
            pending_ = 0;
            if (*saved < minimum_)
                resume_ = probe_ = c.frame + 8;
            else
                probe_ = c.frame + 12;
        }
    }
    tick_ = c.frame;
    context_ = continuous ? &c : nullptr;
    camera_ = camera;
    resting_ = tick_ < resume_;
    return !resting_;
}
void Occlusion::build(const Context& c, const Scene& scene, const Indirect& indirect, Coverage& coverage,
                      Targets& single, Targets& raster, bool continuous, bool temporal, GpuAddress frame,
                      GpuAddress draws, GpuAddress bones, GpuAddress morphs) {
    candidates_.clear();
    triangles_ = submissions_ = 0;
    resting_ = false;
    if (!c.world.environment.occlusionCulling || scene.draws.size() + scene.slots + scene.clusterCount < 512 ||
        scene.triangleCandidates() < 250000) {
        context_ = nullptr;
        if (levels_ && !c.world.environment.occlusionCulling)
            d_.retire(std::move(levels_));
        return;
    }
    if (!scheduled(c, indirect, continuous))
        return;
    if (!select(scene)) {
        pending_ = 0;
        return;
    }
    const uint w = uint(scene.state.screen.x), h = uint(scene.state.screen.y);
    if (continuous && !pending_ && c.frame >= probe_) {
        // A few thousand hidden triangles on a large viewport will rarely
        // pay for rasterising blockers and constructing seven levels.
        pending_ = d_.nextSignal();
        minimum_ = 49152 + w * h / 24 + (raster.samples > 1 ? 2 : 1) * triangles_;
    }
    const uint pitch = ((w + 255) / 256) * 64, rows = ((h + 255) / 256) * 64;
    if (!fine_) {
        fine_ = compute(d_, shader(dxil_PyramidCS));
        coarse_ = compute(d_, shader(dxil_CoarseCS));
    }
    if (!levels_ || levels_->pitch != pitch || levels_->rows != rows) {
        auto next = std::make_shared<Pyramid>(d_, pitch, rows);
        d_.retire(std::move(levels_));
        levels_ = std::move(next);
    }
    auto* cmd = d_.cmd.Get();
    cmd->SetGraphicsRootConstantBufferView(0, frame);
    cmd->SetGraphicsRootShaderResourceView(2, draws);
    cmd->SetGraphicsRootShaderResourceView(3, bones);
    cmd->SetGraphicsRootShaderResourceView(4, morphs);
    cmd->SetGraphicsRootShaderResourceView(5, draws);
    const bool multi = raster.samples > 1;
    render(scene, coverage, single, temporal);
    if (multi)
        render(scene, coverage, raster, temporal);
    d_.mark("occluders");
    auto* buffer = levels_->buffer.Get();
    d_.barrier(buffer, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    const uint args[] = {pitch,
                         rows,
                         w,
                         h,
                         uint(scene.state.raster.x),
                         uint(scene.state.raster.y),
                         single.z.id(),
                         multi ? raster.z.id() : 0,
                         raster.samples};
    cmd->SetComputeRoot32BitConstants(1, uint(std::size(args)), args, 0);
    cmd->SetComputeRootUnorderedAccessView(10, buffer->GetGPUVirtualAddress());
    cmd->SetPipelineState(fine_.Get());
    cmd->Dispatch((w + 31) / 32, (h + 31) / 32, 1);
    d_.uav(buffer);
    cmd->SetPipelineState(coarse_.Get());
    cmd->Dispatch((w + 255) / 256, (h + 255) / 256, 1);
    d_.barrier(buffer, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
    d_.barrier(single.depth.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE, D3D12_RESOURCE_STATE_DEPTH_WRITE);
    if (multi)
        d_.barrier(raster.depth.Get(), D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,
                   D3D12_RESOURCE_STATE_DEPTH_WRITE);
    d_.mark("pyramid");
}
DepthChain Occlusion::depth() const {
    if (candidates_.empty())
        return {};
    return {levels_->pitch, levels_->rows, levels_->buffer->GetGPUVirtualAddress()};
}
Json Occlusion::stats() const {
    return {{"active", !candidates_.empty()}, {"resting", resting_},     {"occluders", candidates_.size()},
            {"draws", submissions_},          {"triangles", triangles_}, {"targetBytes", bytes()}};
}
} // namespace ifscape::render::dx12
