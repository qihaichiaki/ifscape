#include "stage.hpp"
#include "pipeline.hpp"
#include "transport.hpp"
#include "rendering/cube.hpp"
#include "rendering/probe_request.hpp"
#include "CaptureCS.dxil.hpp"
#include <cmath>
#include <stdexcept>

namespace ifscape::render::dx12 {
namespace {
void readback(Device& d, CommandBatch& batch, const Resource& src, State state, void* dest, size_t size) {
    auto cpu = d.buffer(size, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_FLAG_NONE, D3D12_HEAP_TYPE_READBACK);
    d.barrier(src.Get(), state, D3D12_RESOURCE_STATE_COPY_SOURCE);
    d.cmd->CopyBufferRegion(cpu.Get(), 0, src.Get(), 0, size);
    batch.finish(true);
    D3D12_RANGE range{0, size}, noWrites{};
    void* mapped{};
    check(cpu->Map(0, &range, &mapped), "read HDR capture");
    std::memcpy(dest, mapped, size);
    cpu->Unmap(0, &noWrites);
}
Bytes cube(Device& d, CommandBatch& batch, const ProbeRequest& request, SceneData& state,
           const TransportBindings& bindings, Json& report) {
    const auto& c = request.c;
    const int n = c.width;
    auto shaderState = compute(d, shader(dxil_CaptureCS));
    Bytes output(size_t(n) * n * 6 * 8);
    auto buffer = d.buffer(output.size(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    std::array<Vec4, 18> axes;
    for (int i = 0; i < 6; ++i) {
        axes[i * 3] = Vec4(request.basis * cubeAxes[i], 0);
        axes[i * 3 + 1] = Vec4(request.basis * glm::cross(cubeAxes[i], cubeUp[i]), 0);
        axes[i * 3 + 2] = Vec4(request.basis * cubeUp[i], 0);
    }
    auto* cmd = d.cmd.Get();
    d.barrier(buffer.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    cmd->SetPipelineState(shaderState.Get());
    cmd->SetComputeRootConstantBufferView(0, d.constant(state));
    bindings.bind(d);
    cmd->SetComputeRootShaderResourceView(9, d.put<Vec4>(axes));
    cmd->SetComputeRootUnorderedAccessView(10, buffer->GetGPUVirtualAddress());
    cmd->Dispatch((n + 7) / 8, (n + 7) / 8, 6);
    readback(d, batch, buffer, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, output.data(), output.size());
    const auto eye = c.world.camera3d.eye;
    report = {{"size", n},           {"frame", c.frame}, {"scene", c.world.name}, {"origin", {eye.x, eye.y, eye.z}},
              {"renderer", "d3d12"}, {"rays", 6 * n * n}};
    return output;
}
Bytes field(Device& d, CommandBatch& batch, const ProbeRequest& request, SceneData& state,
            const TransportBindings& bindings, Json& report) {
    const auto count = request.grid.validate();
    const uint rays = 6 * request.c.width * request.c.width;
    const uint taps = rays / 256;
    const auto table = d.put(Transport::quadrature(taps));
    Transport transport(d);
    FieldBuffer first(d, count);
    std::optional<FieldBuffer> second;
    if (request.bounces > 1)
        second.emplace(d, count);
    Transport::configure(state, request.grid, request.c.world.environment.irradianceBias);
    state.fieldMix = Vec4(0, 1, float(taps), 1.5f / std::sqrt(float(rays)));
    FieldBuffer* latest = nullptr;
    for (int pass = 0; pass < request.bounces; ++pass) {
        latest = pass % 2 ? &*second : &first;
        transport.project(state, bindings, *latest, table, pass >= 2 ? shaderRead : D3D12_RESOURCE_STATE_COMMON);
        state.fieldMix.x = 1;
        state.fieldSize.w = latest->view.id();
    }
    std::vector<FieldSample> samples(count);
    readback(d, batch, latest->data, shaderRead, samples.data(), latest->bytes);
    auto result = request.encode(samples, report);
    report["renderer"] = "d3d12";
    size_t active = 0;
    for (const auto& sample : samples)
        active += sample.sh[6].w == 0;
    report["rays"] = active * rays * request.bounces;
    report["placementRays"] = bindings.acceleration ? 6 * count * request.bounces : 0;
    return result;
}
} // namespace
#ifdef IFSCAPE_DEV
void LiveField::layout(Json& field) const {
    if (!active_)
        return;
    CommandBatch batch(d_);
    const auto& latest = pair_->buffers[slot_];
    std::vector<FieldSample> samples(count_);
    // The previous submission has finished recording. Its buffer decays
    // to COMMON. This optional inspection is isolated from normal play.
    readback(d_, batch, latest.data, D3D12_RESOURCE_STATE_COMMON, samples.data(), latest.bytes);
    Json adjustments = Json::array();
    uint moved = 0, inactive = 0;
    for (uint i = 0; i < count_; ++i) {
        const auto& sh = samples[i].sh;
        const bool rejected = sh[6].w > 0;
        if (!rejected && sh[3].w == 0 && sh[4].w == 0 && sh[5].w == 0)
            continue;
        adjustments.push_back({i, sh[3].w, sh[4].w, sh[5].w, rejected});
        if (rejected)
            ++inactive;
        else
            ++moved;
    }
    field["adjustments"] = std::move(adjustments);
    field["relocated"] = moved;
    field["inactive"] = inactive;
}
#endif
Bytes Stage::probe(const Context& source, const Json& settings, Json& report) {
    if (!d_.rays)
        throw std::runtime_error("D3D12 lighting capture requires DXR Tier 1.1");
    ProbeRequest request(source, settings);
    const auto& c = request.c;
    CommandBatch batch(d_);
    scene.gather(c, {0, 0, c.width, c.height});
    auto state = scene.state;
    // The ray scene needs non-shadow-casting surfaces and the world-space
    // light masks even when no water or reflective surfaces are displayed.
    scene.state.reflected.w = state.reflected.w = 1;
    state.weather = uint4(0);
    atmosphere_.plan(state, c.world.environment);
    if (!rays_)
        rays_ = std::make_unique<RayScene>(d_);
    const bool geometry = rays_->plan(scene);
    grid_.plan(state);
    if (!geometry)
        state.counts.w = 0;
    const auto frame = d_.constant(state);
    atmosphere_.render(frame);
    TransportBindings bindings{d_.put(scene.draws),  d_.put(scene.bones),  d_.put(scene.shapes),
                               d_.put(scene.lights), d_.put(scene.probes), 0};
    grid_.build(state, frame, bindings.lights);
    if (geometry)
        bindings.acceleration = rays_->build(scene, frame, bindings.draws, bindings.bones, bindings.shapes);
    return request.bounces ? field(d_, batch, request, state, bindings, report)
                           : cube(d_, batch, request, state, bindings, report);
}
} // namespace ifscape::render::dx12
