#include "overlay.hpp"
#include "pipeline.hpp"
#include "QuadVS.dxil.hpp"
#include "QuadPS.dxil.hpp"
#include "LightPS.dxil.hpp"

namespace ifscape::render::dx12 {
Overlay::Overlay(Device& d, Assets& assets, Images& images)
    : d_(d), list_(assets, [&images](const std::string& name) { return images.sheet(name); }) {
    const auto vs = shader(dxil_QuadVS);
    normal_ = Pass{vs, shader(dxil_QuadPS), ldrFormat, Blend::Alpha}.build(d);
    particles_ = Pass{vs, shader(dxil_QuadPS), ldrFormat, Blend::Alpha, Depth::ReverseRead}.build(d);
    lit_ = Pass{vs, shader(dxil_LightPS), ldrFormat, Blend::Multiply}.build(d);
}
int Overlay::draw(const Context& c, CpuView target, CpuView depth) {
    list_.build(c);
    if (list_.vertices().empty())
        return 0;
    const auto cmd = d_.cmd.Get();
    static_assert(sizeof(QuadList::Vertex) == 56);
    const auto vertices = d_.put(list_.vertices());
    const Vec2 scale{2.f / c.width, -2.f / c.height};
    cmd->SetGraphicsRoot32BitConstants(1, 2, &scale, 0);
    ID3D12PipelineState* last = nullptr;
    for (const auto& run : list_.runs()) {
        const bool test = run.depth && depth.ptr;
        auto* pipeline = run.lighting ? lit_.Get() : test ? particles_.Get() : normal_.Get();
        if (last != pipeline) {
            cmd->OMSetRenderTargets(1, &target, false, test ? &depth : nullptr);
            cmd->SetPipelineState(pipeline);
            last = pipeline;
        }
        if (const auto* lights = run.lighting) {
            struct Ellipse {
                Vec4 shape, energy;
            };
            std::array<Ellipse, UI::maxLights> data{};
            for (size_t i = 0; i < lights->lightCount; ++i) {
                const auto& light = c.ui.light(lights->firstLight + i);
                data[i] = {Vec4(light.center, 1.f / light.radius), light.color * (light.color.a * light.strength)};
            }
            cmd->SetGraphicsRootShaderResourceView(3,
                                                   d_.put(std::span<const Ellipse>(data.data(), lights->lightCount)));
        }
        const unsigned args[]{run.sheet.id, unsigned(run.sheet.nearest),
                              run.lighting ? unsigned(run.lighting->lightCount) : 0};
        cmd->SetGraphicsRoot32BitConstants(1, 3, args, 2);
        // Vertex pulling has no input-assembler stream. Set the base address
        // explicitly so every run can index from SV_VertexID zero.
        cmd->SetGraphicsRootShaderResourceView(2, vertices + sizeof(QuadList::Vertex) * run.first);
        cmd->DrawInstanced(run.count, 1, 0, 0);
    }
    return int(list_.runs().size());
}
} // namespace ifscape::render::dx12
