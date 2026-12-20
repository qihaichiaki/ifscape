#include "pipeline.hpp"

namespace ifscape::render::dx12 {
Pipeline Pass::build(Device& d, std::span<const DXGI_FORMAT> targets) const {
    auto result = compile(d.gpu.Get(), d.root.Get(), targets);
    d.validate();
    return result;
}
Pipeline Pass::compile(ID3D12Device* gpu, ID3D12RootSignature* root, std::span<const DXGI_FORMAT> targets) const {
    D3D12_GRAPHICS_PIPELINE_STATE_DESC p{};
    p.pRootSignature = root;
    p.VS = vertex;
    p.PS = pixel;
    auto& target = p.BlendState.RenderTarget[0];
    target.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    target.BlendEnable = blend != Blend::Opaque;
    target.SrcBlend = blend == Blend::Multiply ? D3D12_BLEND_DEST_COLOR : D3D12_BLEND_SRC_ALPHA;
    if (blend == Blend::Premultiplied)
        target.SrcBlend = D3D12_BLEND_ONE;
    target.DestBlend = blend == Blend::Multiply ? D3D12_BLEND_ZERO
                       : blend == Blend::Add    ? D3D12_BLEND_ONE
                                                : D3D12_BLEND_INV_SRC_ALPHA;
    target.BlendOp = target.BlendOpAlpha = D3D12_BLEND_OP_ADD;
    const bool over = blend == Blend::Alpha || blend == Blend::Premultiplied;
    target.SrcBlendAlpha = over ? D3D12_BLEND_ONE : D3D12_BLEND_ZERO;
    target.DestBlendAlpha = over ? D3D12_BLEND_INV_SRC_ALPHA : D3D12_BLEND_ONE;
    target.LogicOp = D3D12_LOGIC_OP_NOOP;
    if (blend == Blend::Max) {
        target.SrcBlend = target.DestBlend = D3D12_BLEND_ONE;
        target.BlendOp = D3D12_BLEND_OP_MAX;
    }
    if (maxSecond) {
        p.BlendState.IndependentBlendEnable = true;
        auto& extra = p.BlendState.RenderTarget[1];
        extra = target;
        extra.BlendEnable = true;
        extra.SrcBlend = extra.DestBlend = D3D12_BLEND_ONE;
        extra.BlendOp = D3D12_BLEND_OP_MAX;
    }
    p.SampleMask = UINT_MAX;
    auto& raster = p.RasterizerState;
    raster.FillMode = D3D12_FILL_MODE_SOLID;
    raster.CullMode = cull;
    raster.FrontCounterClockwise = true;
    raster.DepthClipEnable = true;
    raster.MultisampleEnable = samples > 1;
    auto& ds = p.DepthStencilState;
    ds.DepthEnable = depth != Depth::Off;
    ds.DepthWriteMask = depth == Depth::Write || depth == Depth::ReverseWrite || depth == Depth::Overwrite
                            ? D3D12_DEPTH_WRITE_MASK_ALL
                            : D3D12_DEPTH_WRITE_MASK_ZERO;
    ds.DepthFunc = depth == Depth::Overwrite                                     ? D3D12_COMPARISON_FUNC_ALWAYS
                   : depth == Depth::ReverseRead || depth == Depth::ReverseWrite ? D3D12_COMPARISON_FUNC_GREATER_EQUAL
                   : depth == Depth::Equal                                       ? D3D12_COMPARISON_FUNC_EQUAL
                                                                                 : D3D12_COMPARISON_FUNC_LESS_EQUAL;
    ds.FrontFace.StencilFailOp = ds.FrontFace.StencilDepthFailOp = ds.FrontFace.StencilPassOp = D3D12_STENCIL_OP_KEEP;
    ds.FrontFace.StencilFunc = D3D12_COMPARISON_FUNC_ALWAYS;
    ds.BackFace = ds.FrontFace;
    p.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    p.NumRenderTargets = format == DXGI_FORMAT_UNKNOWN ? 0 : second == DXGI_FORMAT_UNKNOWN ? 1 : 2;
    p.RTVFormats[0] = format;
    p.RTVFormats[1] = second;
    if (!targets.empty()) {
        if (targets.size() > D3D12_SIMULTANEOUS_RENDER_TARGET_COUNT)
            throw std::invalid_argument("D3D12 render target count");
        p.NumRenderTargets = UINT(targets.size());
        for (UINT slot = 0; slot < p.NumRenderTargets; ++slot)
            p.RTVFormats[slot] = targets[slot];
    }
    p.DSVFormat = depth == Depth::Off ? DXGI_FORMAT_UNKNOWN : depthFormat;
    p.SampleDesc.Count = samples;
    Pipeline result;
    const auto hr = gpu->CreateGraphicsPipelineState(&p, IID_PPV_ARGS(&result));
    check(hr, "create graphics pipeline");
    return result;
}
Pipeline compute(Device& d, D3D12_SHADER_BYTECODE shader) {
    D3D12_COMPUTE_PIPELINE_STATE_DESC p{};
    p.pRootSignature = d.root.Get();
    p.CS = shader;
    Pipeline result;
    const auto hr = d.gpu->CreateComputePipelineState(&p, IID_PPV_ARGS(&result));
    d.validate();
    check(hr, "create compute pipeline");
    return result;
}
} // namespace ifscape::render::dx12
