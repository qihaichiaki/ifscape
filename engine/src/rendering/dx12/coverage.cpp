#include "coverage.hpp"
#include "pipeline.hpp"
#include "ScreenVS.dxil.hpp"
#include "SkyPS.dxil.hpp"
#include "MeshVS.dxil.hpp"
#include "MeshPS.dxil.hpp"
#include "MotionVS.dxil.hpp"
#include "MotionPS.dxil.hpp"
#include "RayMeshPS.dxil.hpp"
#include "RayMotionPS.dxil.hpp"
#include "BasicMeshPS.dxil.hpp"
#include "BasicMotionPS.dxil.hpp"
#include "BasicRayMeshPS.dxil.hpp"
#include "BasicRayMotionPS.dxil.hpp"
#include "DepthPS.dxil.hpp"
#include "AveragePS.dxil.hpp"
#include "AverageMotionPS.dxil.hpp"
#include "CompositePS.dxil.hpp"
#include <stdexcept>
#include <chrono>

namespace ifscape::render::dx12 {
namespace {
D3D12_SHADER_BYTECODE surfaceShader(bool temporal, bool traced, bool layered) {
    if (layered)
        return temporal ? (traced ? shader(dxil_RayMotionPS) : shader(dxil_MotionPS))
                        : (traced ? shader(dxil_RayMeshPS) : shader(dxil_MeshPS));
    return temporal ? (traced ? shader(dxil_BasicRayMotionPS) : shader(dxil_BasicMotionPS))
                    : (traced ? shader(dxil_BasicRayMeshPS) : shader(dxil_BasicMeshPS));
}
using Clock = std::chrono::steady_clock;
double elapsed(Clock::time_point start) {
    return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
}
Pass meshPass(uint samples, bool temporal, bool traced, bool layered, bool alpha, bool prepass = false) {
    const auto vs = temporal ? shader(dxil_MotionVS) : shader(dxil_MeshVS);
    const auto ps = surfaceShader(temporal, traced, layered);
    Pass desc{vs, ps, hdrFormat, alpha ? Blend::Alpha : Blend::Opaque,
              alpha    ? Depth::ReverseRead
              : traced || prepass ? Depth::Equal
                       : Depth::ReverseWrite};
    desc.samples = samples;
    if (temporal)
        desc.second = hdrFormat;
    return desc;
}
void support(Device& d, DXGI_FORMAT format, uint samples) {
    D3D12_FEATURE_DATA_MULTISAMPLE_QUALITY_LEVELS levels{format, samples, D3D12_MULTISAMPLE_QUALITY_LEVELS_FLAG_NONE,
                                                         0};
    check(d.gpu->CheckFeatureSupport(D3D12_FEATURE_MULTISAMPLE_QUALITY_LEVELS, &levels, sizeof(levels)),
          "check multisample support");
    if (!levels.NumQualityLevels)
        throw std::runtime_error("D3D12 device cannot render the requested " + std::to_string(samples) + "x coverage");
}
} // namespace
Targets::Targets(Device& d, int w, int h, uint n, bool motion) : width(w), height(h), samples(n), hdr(d), z(d) {
    if (n > 1) {
        support(d, hdrFormat, n);
        support(d, depthFormat, n);
    }
    D3D12_CLEAR_VALUE clear{};
    clear.Format = hdrFormat;
    color = d.texture(hdrFormat, w, h, shaderRead, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET, 1, &clear, 1, 1, n);
    clear.Format = depthFormat;
    clear.DepthStencil = {0, 0};
    depth = d.texture(DXGI_FORMAT_R32_TYPELESS, w, h, D3D12_RESOURCE_STATE_DEPTH_WRITE,
                      D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL, 1, &clear, 1, 1, n);
    rtv.init(d.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1);
    dsv.init(d.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_DSV, 2);
    d.gpu->CreateRenderTargetView(color.Get(), nullptr, rtv.cpu(0));
    d.gpu->CreateShaderResourceView(color.Get(), nullptr, hdr.cpu());
    D3D12_DEPTH_STENCIL_VIEW_DESC out{};
    out.Format = depthFormat;
    out.ViewDimension = n > 1 ? D3D12_DSV_DIMENSION_TEXTURE2DMS : D3D12_DSV_DIMENSION_TEXTURE2D;
    d.gpu->CreateDepthStencilView(depth.Get(), &out, dsv.cpu(0));
    out.Flags = D3D12_DSV_FLAG_READ_ONLY_DEPTH;
    d.gpu->CreateDepthStencilView(depth.Get(), &out, dsv.cpu(1));
    D3D12_SHADER_RESOURCE_VIEW_DESC in{};
    in.Format = DXGI_FORMAT_R32_FLOAT;
    in.ViewDimension = n > 1 ? D3D12_SRV_DIMENSION_TEXTURE2DMS : D3D12_SRV_DIMENSION_TEXTURE2D;
    in.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    if (n == 1)
        in.Texture2D.MipLevels = 1;
    d.gpu->CreateShaderResourceView(depth.Get(), &in, z.cpu());
    if (motion)
        velocity = std::make_unique<ColorSurface>(d, w, h, hdrFormat, n);
}
size_t Targets::bytes() const {
    return size_t(width) * height * (velocity ? 20 : 12) * samples;
}

Targets& Coverage::plan(Targets& output, uint n, bool temporal) {
    if (n == 1) {
        if (multi_)
            d_.retire(std::move(multi_));
        return output;
    }
    if (n != 2 && n != 4)
        throw std::runtime_error("expected 1, 2 or 4 samples");
    if (!multi_ || multi_->width != output.width || multi_->height != output.height || multi_->samples != n ||
        bool(multi_->velocity) != temporal) {
        auto next = std::make_shared<Targets>(d_, output.width, output.height, n, temporal);
        d_.retire(std::move(multi_));
        multi_ = std::move(next);
    }
    return *multi_;
}
ID3D12PipelineState* Coverage::depth(uint n, bool temporal) {
    auto& p = passes_[n / 2].depth[temporal];
    if (!p) {
        Pass desc{temporal ? shader(dxil_MotionVS) : shader(dxil_MeshVS), shader(dxil_DepthPS), DXGI_FORMAT_UNKNOWN,
                  Blend::Opaque, Depth::ReverseWrite};
        desc.samples = n;
        p = desc.build(d_);
    }
    return p.Get();
}
void Coverage::finish(bool wait) {
    auto* target = pending_;
    const bool blocked = job_.wait_for(std::chrono::seconds(0)) != std::future_status::ready;
    if (!wait && blocked)
        return;
    pending_ = nullptr;
    const auto start = Clock::now();
    try {
        target->pipeline = job_.get();
        ++prepared_;
        target->prepared = true;
        if (blocked) {
            ++waits_;
            waitMs_ += elapsed(start);
        }
    } catch (const std::exception&) {
        // A speculative failure must not cancel an unrelated scene. Stop
        // anticipating and let an actual request use the checked build.
        ++failed_;
        if (wait)
            throw;
    }
}
void Coverage::schedule(MaterialPipeline& target, const Pass& desc) {
    if (pending_ || target.pipeline || failed_)
        return;
    try {
        // Only the device, root signature and embedded bytecode cross
        // threads. Commands and validation remain on the render thread.
        job_ = std::async(std::launch::async,
                          [desc, gpu = d_.gpu, root = d_.root] { return desc.compile(gpu.Get(), root.Get()); });
        pending_ = &target;
    } catch (const std::system_error&) {
        ++failed_;
    }
}
void Coverage::anticipate(bool temporal, bool traced) {
    if (pending_)
        finish(false);
    if (!images_.streamedMeshes || pending_ || failed_)
        return;
    // Only warm the active MSAA, depth and history configuration. Both
    // embedded materials and local scene patches can change the variant.
    const auto n = samples();
    auto& group = passes_[n / 2];
    for (bool layered : {false, true}) {
        auto& p = group.opaque[temporal][traced][layered];
        if (!p.pipeline)
            return schedule(p, meshPass(n, temporal, traced, layered, false));
    }
    if (images_.streamedAlpha)
        for (bool layered : {false, true}) {
            auto& p = group.alpha[traced][layered];
            if (!p.pipeline)
                return schedule(p, meshPass(n, false, traced, layered, true));
        }
}
ID3D12PipelineState* Coverage::require(MaterialPipeline& p, const Pass& desc) {
    if (pending_ == &p)
        finish(true);
    if (p.prepared) {
        ++hits_;
        p.prepared = false;
    }
    if (!p.pipeline) {
        const auto start = Clock::now();
        p.pipeline = desc.build(d_);
        ++built_;
        buildMs_ += elapsed(start);
    }
    return p.pipeline.Get();
}
Json Coverage::materials() const {
    return {{"prepared", prepared_}, {"used", hits_},   {"waits", waits_},     {"waitMs", waitMs_},
            {"failed", failed_},     {"built", built_}, {"buildMs", buildMs_}, {"pending", pending_ != nullptr}};
}
ID3D12PipelineState* Coverage::opaque(uint n, bool temporal, bool traced, bool layered, bool prepass) {
    auto& p = passes_[n / 2].opaque[temporal][traced ? 1 : prepass ? 2 : 0][layered];
    return require(p, meshPass(n, temporal, traced, layered, false, prepass));
}
ID3D12PipelineState* Coverage::sky(uint n) {
    auto& p = passes_[n / 2].sky;
    if (!p) {
        Pass desc{shader(dxil_ScreenVS), shader(dxil_SkyPS), hdrFormat, Blend::Opaque, Depth::Equal};
        desc.samples = n;
        p = desc.build(d_);
    }
    return p.Get();
}
void Coverage::alpha(bool traced, bool layered) {
    auto& p = passes_[samples() / 2].alpha[traced][layered];
    auto* pipeline = require(p, meshPass(samples(), false, traced, layered, true));
    auto* cmd = d_.cmd.Get();
    if (multi_ && multi_->velocity) {
        // Reuse opaque color storage and its per-sample depth test. Alpha
        // accumulates over transparent black, separate from history.
        d_.barrier(multi_->color.Get(), shaderRead, D3D12_RESOURCE_STATE_RENDER_TARGET);
        const auto color = multi_->rtv.cpu(0);
        const auto depth = multi_->depthTarget();
        cmd->OMSetRenderTargets(1, &color, false, &depth);
        constexpr float clear[4]{};
        cmd->ClearRenderTargetView(color, clear, 0, nullptr);
    }
    cmd->SetPipelineState(pipeline);
}
void Coverage::composite(Targets& output) {
    if (!composite_)
        composite_ =
            Pass{shader(dxil_ScreenVS), shader(dxil_CompositePS), hdrFormat, Blend::Premultiplied, Depth::Off}.build(
                d_);
    auto* cmd = d_.cmd.Get();
    const auto target = output.rtv.cpu(0);
    cmd->OMSetRenderTargets(1, &target, false, nullptr);
    d_.barrier(multi_->color.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, shaderRead);
    const uint args[] = {multi_->hdr.id(), 0, 0, samples()};
    cmd->SetGraphicsRoot32BitConstants(1, 4, args, 0);
    cmd->SetPipelineState(composite_.Get());
    cmd->DrawInstanced(3, 1, 0, 0);
}
void Coverage::resolve(Targets& output, CpuView velocity) {
    auto& source = *multi_;
    const bool temporal = bool(source.velocity);
    auto& pipeline = mix_[temporal];
    if (!pipeline) {
        Pass desc{shader(dxil_ScreenVS), temporal ? shader(dxil_AverageMotionPS) : shader(dxil_AveragePS), hdrFormat,
                  Blend::Opaque, Depth::Overwrite};
        if (temporal)
            desc.second = hdrFormat;
        pipeline = desc.build(d_);
    }
    auto* cmd = d_.cmd.Get();
    const CpuView targets[]{output.rtv.cpu(0), velocity};
    const auto z = output.depthTarget();
    cmd->OMSetRenderTargets(temporal ? 2 : 1, targets, false, &z);
    d_.barrier(source.color.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, shaderRead);
    d_.barrier(source.depth.Get(), D3D12_RESOURCE_STATE_DEPTH_WRITE, shaderRead);
    if (temporal)
        source.velocity->read(d_);
    const uint args[] = {source.hdr.id(), source.z.id(), temporal ? source.velocity->view.id() : 0, source.samples};
    cmd->SetGraphicsRoot32BitConstants(1, 4, args, 0);
    cmd->SetPipelineState(pipeline.Get());
    cmd->DrawInstanced(3, 1, 0, 0);
    d_.barrier(source.depth.Get(), shaderRead, D3D12_RESOURCE_STATE_DEPTH_WRITE);
    d_.mark("coverage");
}
} // namespace ifscape::render::dx12
