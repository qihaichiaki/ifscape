#include "stage.hpp"
#include "pipeline.hpp"
#include "MeshVS.dxil.hpp"
#include "MeshPS.dxil.hpp"
#include "RayMeshPS.dxil.hpp"
#include "DepthPS.dxil.hpp"
#include "MotionVS.dxil.hpp"
#include "ScreenVS.dxil.hpp"
#include "SkyPS.dxil.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape::render::dx12 {
Stage::Targets::Targets(Device& d, int w, int h) : width(w), height(h), hdr(d), z(d) {
    color = d.texture(hdrFormat, w, h, shaderRead, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET);
    D3D12_CLEAR_VALUE clear{};
    clear.Format = depthFormat;
    clear.DepthStencil = {0, 0};
    depth = d.texture(DXGI_FORMAT_R32_TYPELESS, w, h, D3D12_RESOURCE_STATE_DEPTH_WRITE,
                      D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL, 1, &clear);
    rtv.init(d.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1);
    dsv.init(d.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_DSV, 1);
    d.gpu->CreateRenderTargetView(color.Get(), nullptr, rtv.cpu(0));
    d.gpu->CreateShaderResourceView(color.Get(), nullptr, hdr.cpu());
    D3D12_DEPTH_STENCIL_VIEW_DESC out{};
    out.Format = depthFormat;
    out.ViewDimension = D3D12_DSV_DIMENSION_TEXTURE2D;
    d.gpu->CreateDepthStencilView(depth.Get(), &out, dsv.cpu(0));
    D3D12_SHADER_RESOURCE_VIEW_DESC in{};
    in.Format = DXGI_FORMAT_R32_FLOAT;
    in.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
    in.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    in.Texture2D.MipLevels = 1;
    d.gpu->CreateShaderResourceView(depth.Get(), &in, z.cpu());
}
Stage::Stage(Device& d, Assets& a, Images& images)
    : d_(d), indirect_(d), temporal_(d), grid_(d), post_(d), ambient_(d), reflections_(d), effects_(d, images),
      clouds_(d), scene(d, a, images) {
    const auto vertex = shader(dxil_MeshVS), pixel = shader(dxil_MeshPS), screen = shader(dxil_ScreenVS);
    solid_ = Pass{vertex, pixel, hdrFormat, Blend::Opaque, Depth::ReverseWrite}.build(d);
    transparent_ = Pass{vertex, pixel, hdrFormat, Blend::Alpha, Depth::ReverseRead}.build(d);
    sky_ = Pass{screen, shader(dxil_SkyPS), hdrFormat, Blend::Opaque, Depth::Equal}.build(d);
}
int Stage::render(const Context& c, Viewport viewport, int w, int h, CpuView target, bool continuous) {
    if (!buffers_ || buffers_->width != w || buffers_->height != h) {
        auto next = std::make_shared<Targets>(d_, w, h);
        d_.retire(std::move(buffers_));
        buffers_ = std::move(next);
    }
    auto& b = *buffers_;
    const auto cmd = d_.cmd.Get();
    scene.gather(c, viewport);
    effects_.gather(c);
    reflections_.plan(scene, w, h);
    scene.state.reflected.w = c.world.ocean.has_value();
    const auto& env = c.world.environment;
    const bool contact = env.horizonOcclusion && env.ambientOcclusion > 0 &&
                         std::any_of(scene.draws.begin(), scene.draws.begin() + scene.opaque,
                                     [](const DrawData& item) { return !(item.flags.y & Unlit); });
    tracing_ = scene.opaque && (c.world.ocean || reflections_.active() || contact ||
                                (scene.state.sunLight.w > 0 && env.intensity > 0) ||
                                std::any_of(scene.lights.begin(), scene.lights.end(),
                                            [](const SceneLight& light) { return light.volume.x > 0; }));
    if (tracing_) {
        if (!d_.rays)
            throw std::runtime_error(
                "D3D12 shadows, ambient visibility, reflections and water over geometry require DXR Tier 1.1");
        if (!rays_) {
            const auto vertex = shader(dxil_MeshVS), pixel = shader(dxil_RayMeshPS);
            const auto prepass = shader(dxil_DepthPS);
            depthOnly_ = Pass{vertex, prepass, DXGI_FORMAT_UNKNOWN, Blend::Opaque, Depth::ReverseWrite}.build(d_);
            motionDepth_ =
                Pass{shader(dxil_MotionVS), prepass, DXGI_FORMAT_UNKNOWN, Blend::Opaque, Depth::ReverseWrite}.build(d_);
            shadowSolid_ = Pass{vertex, pixel, hdrFormat, Blend::Opaque, Depth::Equal}.build(d_);
            shadowAlpha_ = Pass{vertex, pixel, hdrFormat, Blend::Alpha, Depth::ReverseRead}.build(d_);
            rays_ = std::make_unique<RayScene>(d_);
        }
        tracing_ = rays_->plan(scene);
    }
    const bool temporal = temporal_.begin(c, scene, viewport, w, h, continuous, tracing_);
    ambient_.plan(scene.state, tracing_ && contact, w, h, b.z.id());
    grid_.plan(scene.state);
    clouds_.plan(scene.state, c, viewport);
    const auto frame = d_.constant(scene.state);
    const auto draws = d_.put(scene.draws);
    const auto bones = d_.put(scene.bones);
    const auto morphs = d_.put(scene.shapes);
    const auto lights = d_.put(scene.lights);
    const auto probes = d_.put(scene.probes);
    d_.mark("gather");
    indirect_.build(scene, frame, draws);
    d_.mark("visibility");
    grid_.build(scene.state, frame, lights);
    if (tracing_) {
        const auto tlas = rays_->build(scene, frame, draws, bones, morphs);
        cmd->SetGraphicsRootShaderResourceView(8, tlas);
        d_.mark("rayScene");
    }
    const auto hdr = b.rtv.cpu(0);
    const int weather = clouds_.render(frame, viewport);
    const auto z = depth();
    d_.barrier(b.color.Get(), shaderRead, D3D12_RESOURCE_STATE_RENDER_TARGET);
    cmd->ClearDepthStencilView(z, D3D12_CLEAR_FLAG_DEPTH, 0, 0, 0, nullptr);
    cmd->OMSetRenderTargets(1, &hdr, false, &z);
    cmd->SetGraphicsRootConstantBufferView(0, frame);
    cmd->SetGraphicsRootShaderResourceView(2, draws);
    cmd->SetGraphicsRootShaderResourceView(3, bones);
    cmd->SetGraphicsRootShaderResourceView(4, morphs);
    cmd->SetGraphicsRootShaderResourceView(5, indirect_.visible());
    cmd->SetGraphicsRootShaderResourceView(6, lights);
    cmd->SetGraphicsRootShaderResourceView(7, probes);
    passes_ = 0;
    if (tracing_) {
        if (ambient_.active())
            ambient_.bind(z, temporal);
        else {
            cmd->OMSetRenderTargets(0, nullptr, false, &z);
            cmd->SetPipelineState(temporal ? motionDepth_.Get() : depthOnly_.Get());
        }
        indirect_.execute(0, scene.opaque);
        ++passes_;
        d_.mark("depthPrepass");
        if (ambient_.active())
            ambient_.shade(b.depth.Get());
        if (reflections_.active()) {
            reflections_.bind(z, temporal);
            indirect_.execute(0, scene.opaque);
            ++passes_;
            reflections_.finish();
        }
        if (!temporal)
            cmd->OMSetRenderTargets(1, &hdr, false, &z);
    }
    auto* opaque = temporal ? temporal_.attach(hdr, z, tracing_) : (tracing_ ? shadowSolid_.Get() : solid_.Get());
    if (scene.opaque) {
        cmd->SetPipelineState(opaque);
        indirect_.execute(0, scene.opaque);
        ++passes_;
    }
    d_.mark("opaque");
    const auto water = water_.draw(d_, c, scene.state, tracing_, viewport, hdr, temporal_.velocityTarget(), z);
    if (temporal)
        cmd->OMSetRenderTargets(1, &hdr, false, &z);
    cmd->SetPipelineState(sky_.Get());
    cmd->DrawInstanced(3, 1, 0, 0);
    d_.mark("sky");
    if (temporal) {
        temporal_.resolve(b.color.Get(), b.hdr.id());
        cmd->OMSetRenderTargets(1, &hdr, false, &z);
        d_.mark("temporal");
    }
    if (scene.opaque < scene.draws.size()) {
        cmd->SetPipelineState(tracing_ ? shadowAlpha_.Get() : transparent_.Get());
        indirect_.execute(scene.opaque, uint(scene.draws.size()) - scene.opaque);
        ++passes_;
    }
    d_.mark("transparent");
    CpuView focus{};
    const bool hasGlass = scene.opaque < scene.draws.size();
    if (post_.lens.begin(viewport, w, h, c.world.camera3d, hasGlass || effects_.active())) {
        focus = post_.lens.glass(z);
        if (hasGlass) {
            indirect_.execute(scene.opaque, uint(scene.draws.size()) - scene.opaque);
            ++passes_;
            d_.mark("glassDepth");
        }
    }
    const bool readDepth = effects_.active() || post_.lens.active() || scene.state.traceSettings.w > 0;
    if (readDepth)
        d_.barrier(b.depth.Get(), D3D12_RESOURCE_STATE_DEPTH_WRITE, shaderRead);
    const auto effects = effects_.active() ? effects_.render(hdr, b.z.id(), focus) : 0;
    if (focus.ptr)
        post_.lens.finishGlass();
    cmd->OMSetRenderTargets(1, &target, false, nullptr);
    d_.barrier(b.color.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, shaderRead);
    const auto post = post_.render(c, viewport, b.hdr.id(), b.z.id(), target, scene.state, tracing_);
    if (readDepth)
        d_.barrier(b.depth.Get(), shaderRead, D3D12_RESOURCE_STATE_DEPTH_WRITE);
    return passes_ + 1 + weather + water + int(temporal) + post + effects + (ambient_.active() ? 3 : 0) +
           int(reflections_.active() && tracing_);
}
Json Stage::stats() const {
    auto result = scene.stats();
    indirect_.stats(result);
    result["indirectPasses"] = passes_;
    result["temporal"] = temporal_.stats();
    result["post"] = post_.stats();
    result["effects"] = effects_.stats();
    result["ocean"] = water_.stats();
    result["clouds"] = clouds_.stats();
    result["horizonOcclusion"] = ambient_.stats();
    result["reflections"] = reflections_.stats();
    result["hdr"] = true;
    result["clusters"] = grid_.stats(scene.state);
    if (tracing_)
        result["dxr"] = rays_->stats();
    if (buffers_)
        result["targetBytes"] = size_t(buffers_->width) * buffers_->height * 12 + temporal_.bytes() + post_.bytes() +
                                ambient_.bytes() + reflections_.bytes();
    return result;
}
} // namespace ifscape::render::dx12
