#include "transport.hpp"
#include "pipeline.hpp"
#include "TransportCS.dxil.hpp"
#include "SolidTransportCS.dxil.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render::dx12 {
void TransportBindings::bind(Device& d) const {
    auto* cmd = d.cmd.Get();
    cmd->SetComputeRootShaderResourceView(2, draws);
    cmd->SetComputeRootShaderResourceView(3, bones);
    cmd->SetComputeRootShaderResourceView(4, shapes);
    cmd->SetComputeRootShaderResourceView(6, lights);
    cmd->SetComputeRootShaderResourceView(7, probes);
    cmd->SetComputeRootShaderResourceView(8, acceleration);
}
TransportBuffer::TransportBuffer(Device& d, size_t byteCount) : view(d), bytes(byteCount) {
    data = d.buffer(bytes, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    D3D12_SHADER_RESOURCE_VIEW_DESC desc{};
    desc.Format = DXGI_FORMAT_R32_TYPELESS;
    desc.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
    desc.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    desc.Buffer.NumElements = UINT(bytes / 4);
    desc.Buffer.Flags = D3D12_BUFFER_SRV_FLAG_RAW;
    d.gpu->CreateShaderResourceView(data.Get(), &desc, view.cpu());
}
Transport::Transport(Device& d) : d_(d) {
}
namespace {
float reverseBits(uint value) {
    float result = 0, place = .5f;
    while (value) {
        result += (value & 1) * place;
        value >>= 1;
        place *= .5f;
    }
    return result;
}
Vec3 oct(float u, float v) {
    Vec3 p(u, v, 1.f - std::abs(u) - std::abs(v));
    if (p.z < 0) {
        p.x = std::copysign(1.f - std::abs(v), u);
        p.y = std::copysign(1.f - std::abs(u), v);
    }
    return p;
}
} // namespace
std::vector<Transport::Tap> Transport::quadrature(uint count, uint phase) {
    static_assert(sizeof(Tap) == 64);
    std::vector<Tap> table(256 * count);
    double solid = 0;
    std::array<double, 9> mean{};
    for (uint lane = 0; lane < 256; ++lane) {
        double weight = 0;
        for (uint i = 0; i < count; ++i) {
            // Stratify inside each octahedral texel. The normalization
            // Jacobian of a point p on a planar octant is 1 / |p|^3.
            float a = (i + .5f) / count, b = glm::fract(reverseBits(i) + .5f / count);
            if (phase) {
                a = glm::fract(a + .754877666f * phase);
                b = glm::fract(b + .569840296f * phase);
            }
            const auto p = oct(((lane % 16) + a) / 8.f - 1, ((lane / 16) + b) / 8.f - 1);
            const auto inv = 1.f / glm::length(p);
            const auto dir = p * inv;
            const auto x = dir.x, y = dir.y, z = dir.z;
            const float area = inv * inv * inv;
            auto& tap = table[i * 256 + lane];
            tap.direction = Vec4(dir, area);
            tap.factors = {1.f,
                           2 * y,
                           2 * z,
                           2 * x,
                           3.75f * x * y,
                           3.75f * y * z,
                           (5.f / 16) * (3 * z * z - 1),
                           3.75f * z * x,
                           (15.f / 16) * (x * x - y * y)};
            for (size_t j = 1; j < 9; ++j)
                mean[j] += area * tap.factors[j];
            solid += area;
            weight += area;
        }
        for (uint i = 0; i < count; ++i) {
            auto& tap = table[i * 256 + lane];
            tap.factors[0] = tap.direction.w;
            tap.direction.w /= float(weight);
        }
    }
    for (auto& tap : table) {
        double scale = tap.factors[0] / solid;
        tap.factors[0] = 1;
        for (size_t j = 0; j < 9; ++j)
            tap.factors[j] = float((tap.factors[j] - mean[j] / solid) * scale);
    }
    return table;
}
void Transport::configure(SceneData& state, const FieldGrid& grid, float bias) {
    state.fieldOrigin = Vec4(grid.origin, bias);
    state.fieldSpacing = Vec4(grid.spacing, 1.f / grid.range());
    state.fieldSize = uint4(grid.counts[0], grid.counts[1], grid.counts[2], 0);
}
void Transport::project(const SceneData& state, const TransportBindings& scene, const FieldBuffer& target,
                        GpuAddress table, State from, uint phase, uint phases, float memory,
                        const FieldUpdate& update) {
    auto* cmd = d_.cmd.Get();
    const bool glass = state.transmitted.w > 0;
    auto& pass = shaders_[glass];
    if (!pass)
        pass = compute(d_, glass ? shader(dxil_TransportCS) : shader(dxil_SolidTransportCS));
    cmd->SetPipelineState(pass.Get());
    cmd->SetComputeRootConstantBufferView(0, d_.constant(state));
    scene.bind(d_);
    cmd->SetComputeRootShaderResourceView(9, table);
    cmd->SetComputeRoot32BitConstant(1, phase, 1);
    cmd->SetComputeRoot32BitConstant(1, phases - 1u, 2);
    cmd->SetComputeRoot32BitConstants(1, 1, &memory, 3);
    cmd->SetComputeRoot32BitConstants(1, sizeof(update) / sizeof(uint), &update, 4);
    cmd->SetComputeRootUnorderedAccessView(10, target.data->GetGPUVirtualAddress());
    d_.barrier(target.data.Get(), from, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    const uint count = uint(target.bytes / sizeof(FieldSample));
    const uint batch = std::min(4096u, 4096u / uint(state.fieldMix.z));
    for (uint first = 0; first < count; first += batch) {
        cmd->SetComputeRoot32BitConstant(1, first, 0);
        cmd->Dispatch(std::min(batch, count - first), 1, 1);
    }
    d_.barrier(target.data.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, shaderRead);
}
} // namespace ifscape::render::dx12
