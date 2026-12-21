#include "stage.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render::dx12 {
Stage::Stage(Device& d, Assets& a, Images& images)
    : d_(d), indirect_(d), occlusion_(d), temporal_(d), coverage_(d, images), grid_(d), post_(d), ambient_(d),
      reflections_(d, Path::Reflection), refractions_(d, Path::Refraction), effects_(d, images), clouds_(d),
      atmosphere_(d), field_(d), caustics_(d), scene(d, a, images) {
}
void Stage::trim(const Assets::Names& keep) {
    const auto dropped = scene.trim(keep);
    if (rays_)
        rays_->release(dropped);
}
int Stage::render(const Context& c, Viewport viewport, int w, int h, CpuView target, bool continuous, float fraction) {
    const auto& env = c.world.environment;
    const auto display = viewport;
    if (env.renderScale < 1) {
        const int rw = std::max(1, int(std::lround(viewport.width * env.renderScale)));
        const int rh = std::max(1, int(std::lround(viewport.height * env.renderScale)));
        if (rw != viewport.width || rh != viewport.height) {
            w = rw;
            h = rh;
            viewport = {0, 0, w, h};
            d_.viewport(viewport);
        }
    }
    if (!buffers_ || buffers_->width != w || buffers_->height != h) {
        auto next = std::make_shared<Targets>(d_, w, h);
        d_.retire(std::move(buffers_));
        buffers_ = std::move(next);
    }
    auto& b = *buffers_;
    const auto cmd = d_.cmd.Get();
    scene.gather(c, viewport, true, fraction);
    if (viewport.width != display.width || viewport.height != display.height)
        scene.state.display = {display.width, display.height, float(viewport.width) / display.width,
                               float(viewport.height) / display.height};
    effects_.gather(c, scene.particleFields, scene.display);
    reflections_.plan(scene, w, h);
    refractions_.plan(scene, w, h);
    const bool live = field_.plan(c, scene.state, continuous);
    scene.state.reflected.w = c.world.ocean.has_value() || live || refractions_.active();
    const bool contact = env.horizonOcclusion && env.ambientOcclusion > 0 &&
                         std::any_of(scene.draws.begin(), scene.draws.begin() + scene.opaque,
                                     [](const DrawData& item) { return !(item.flags.y & Unlit); });
    tracing_ = scene.opaque && (scene.state.reflected.w || reflections_.active() || contact ||
                                (scene.state.sunLight.w > 0 && env.intensity > 0) ||
                                std::any_of(scene.lights.begin(), scene.lights.end(),
                                            [](const SceneLight& light) { return light.volume.x > 0; }));
    if (tracing_) {
        if (!d_.rays)
            throw std::runtime_error(
                "D3D12 shadows, ambient visibility, reflections and water over geometry require DXR Tier 1.1");
        if (!rays_)
            rays_ = std::make_unique<RayScene>(d_);
        tracing_ = rays_->plan(scene);
    }
    const bool temporal = temporal_.begin(c, scene, viewport, display, w, h, continuous);
    // Keep silhouette, shading, depth and canvas resolution independent of
    // the number of secondary samples. Evaluate the medium on a stable grid
    // even when a cut resets temporal history for a single frame.
    const bool accumulated = scene.state.previousWind.w > 1;
    const bool adaptive = env.adaptiveRays && accumulated;
    const float pixels = float(viewport.width) * viewport.height;
    const bool dense = pixels > 2560.f * 1440.f;
    const float scale = env.adaptiveRays ? std::min(.5f, std::sqrt((960.f * 540.f) / pixels)) : .5f;
    scene.state.rayBudget = {adaptive ? (dense ? 4u : 6u) : 0u,
                             !accumulated ? 10u : adaptive && dense ? 1u : 2u,
                             std::max(1u, uint(std::lround(viewport.width * scale))),
                             std::max(1u, uint(std::lround(viewport.height * scale)))};
    auto& raster = coverage_.plan(b, env.samples, temporal);
    ambient_.plan(scene.state, tracing_ && contact, w, h, b.z.id());
    if (scene.linework)
        scene.state.contact.x = b.z.id();
    grid_.plan(scene.state);
    clouds_.plan(scene.state, c, viewport);
    atmosphere_.plan(scene.state, env);
    caustics_.plan(env, scene, tracing_);
    const auto frame = d_.constant(scene.state);
    const auto draws = d_.put(scene.draws);
    const auto bones = d_.put(scene.bones);
    const auto morphs = d_.put(scene.shapes);
    const auto lights = d_.put(scene.lights);
    const auto probes = d_.put(scene.probes);
    d_.mark("gather");
    occlusion_.build(c, scene, indirect_, coverage_, b, raster, continuous, temporal, frame, draws, bones, morphs);
    indirect_.build(scene, frame, draws, occlusion_.depth());
    d_.mark("visibility");
    grid_.build(scene.state, frame, lights);
    GpuAddress tlas = 0;
    if (tracing_) {
        tlas = rays_->build(scene, frame, draws, bones, morphs);
        cmd->SetGraphicsRootShaderResourceView(8, tlas);
        d_.mark("rayScene");
    }
    const auto hdr = b.rtv.cpu(0);
    atmosphere_.render(frame);
    const int weather = clouds_.render(frame, viewport);
    const TransportBindings bindings{draws, bones, morphs, lights, probes, tlas};
    caustics_.render(frame, bindings);
    if (live)
        field_.render(scene.state, bindings);
    const auto z = b.depthTarget();
    d_.barrier(b.color.Get(), shaderRead, D3D12_RESOURCE_STATE_RENDER_TARGET);
    cmd->ClearDepthStencilView(z, D3D12_CLEAR_FLAG_DEPTH, 0, 0, 0, nullptr);
    cmd->SetGraphicsRootConstantBufferView(0, frame);
    cmd->SetGraphicsRootShaderResourceView(2, draws);
    cmd->SetGraphicsRootShaderResourceView(3, bones);
    cmd->SetGraphicsRootShaderResourceView(4, morphs);
    cmd->SetGraphicsRootShaderResourceView(5, indirect_.visible());
    cmd->SetGraphicsRootShaderResourceView(6, lights);
    cmd->SetGraphicsRootShaderResourceView(7, probes);
    passes_ = 0;
    const auto prepass = [&](CpuView depth, uint n, bool normals) {
        if (normals)
            ambient_.bind(depth, temporal);
        else {
            cmd->OMSetRenderTargets(0, nullptr, false, &depth);
            cmd->SetPipelineState(coverage_.depth(n, temporal));
        }
        passes_ += indirect_.execute(0, scene.opaque);
    };
    const bool multi = raster.samples > 1;
    // Evaluate contact shadows and reflection guides once at the centre
    // of the pixel. Visibility for the colour pass uses the full pattern.
    if (scene.linework || (tracing_ && (!multi || ambient_.active() || reflections_.active() || refractions_.active()))) {
        prepass(z, 1, ambient_.active());
        d_.mark("depthPrepass");
        if (ambient_.active())
            ambient_.shade(b.depth.Get());
        for (auto* pass : {&reflections_, &refractions_}) {
            if (!pass->active())
                continue;
            pass->bind(z, temporal);
            passes_ += indirect_.execute(0, scene.opaque);
            pass->finish();
        }
    }
    const auto surface = raster.rtv.cpu(0);
    const auto depth = raster.depthTarget();
    if (multi) {
        d_.barrier(raster.color.Get(), shaderRead, D3D12_RESOURCE_STATE_RENDER_TARGET);
        cmd->ClearDepthStencilView(depth, D3D12_CLEAR_FLAG_DEPTH, 0, 0, 0, nullptr);
        if (tracing_) {
            prepass(depth, raster.samples, false);
            d_.mark("sampleDepth");
        }
    }
    const auto velocity = raster.velocity ? raster.velocity->write(d_) : temporal_.writeVelocity();
    const CpuView targets[]{surface, velocity};
    if (temporal) {
        constexpr float clear[4]{};
        cmd->ClearRenderTargetView(velocity, clear, 0, nullptr);
    }
    // Opaque ink taps the centre-sample depth buffer. A read-only DSV
    // keeps early Z on single-sample targets, with no screen-sized copy.
    const auto read = scene.linework && !multi;
    const auto shadingDepth = read ? b.readOnlyDepth() : depth;
    const State depthRead = D3D12_RESOURCE_STATE_DEPTH_READ | D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE;
    if (scene.linework)
        d_.barrier(b.depth.Get(), D3D12_RESOURCE_STATE_DEPTH_WRITE, depthRead);
    cmd->OMSetRenderTargets(temporal ? 2 : 1, targets, false, &shadingDepth);
    if (scene.opaque) {
        cmd->SetPipelineState(coverage_.opaque(raster.samples, temporal, tracing_, scene.layeredOpaque, read));
        passes_ += indirect_.execute(0, scene.opaque);
    }
    d_.mark("opaque");
#ifdef IFSCAPE_DEV
    if (analysis_ && scene.opaque) {
        // Reuse this exact frame's lights, poses, visibility, ray scene and
        // temporal jitter. The diagnostic targets have independent depth.
        recordSurfaces(w, h);
        cmd->OMSetRenderTargets(temporal ? 2 : 1, targets, false, &shadingDepth);
    }
#endif
    if (scene.linework) {
        d_.barrier(b.depth.Get(), depthRead, D3D12_RESOURCE_STATE_DEPTH_WRITE);
        if (read)
            cmd->OMSetRenderTargets(temporal ? 2 : 1, targets, false, &depth);
    }
    const auto water = water_.draw(d_, c, scene, tracing_, viewport, surface, velocity, depth, raster.samples);
    if (temporal)
        cmd->OMSetRenderTargets(1, &surface, false, &depth);
    cmd->SetPipelineState(coverage_.sky(raster.samples));
    cmd->DrawInstanced(3, 1, 0, 0);
    d_.mark("sky");
    if (temporal) {
        if (multi)
            coverage_.resolve(b, temporal_.writeVelocity());
        temporal_.resolve(b, raster.hdr.id(), raster.samples, frame);
        cmd->OMSetRenderTargets(1, &hdr, false, &z);
        if (temporal_.reconstructed()) {
            constexpr float clear[4]{};
            cmd->ClearRenderTargetView(hdr, clear, 0, nullptr);
        }
    }
    if (scene.opaque < scene.draws.size()) {
        coverage_.alpha(tracing_, scene.layeredAlpha || refractions_.active());
        passes_ += indirect_.execute(scene.opaque, uint(scene.draws.size()) - scene.opaque);
        if (multi && temporal)
            coverage_.composite(b);
    }
    d_.mark("transparent");
    if (multi && !temporal)
        coverage_.resolve(b, {});
    CpuView focus{};
    const bool hasGlass = scene.opaque < scene.draws.size();
    if (post_.lens.begin(viewport, w, h, scene.display.camera, hasGlass || effects_.active())) {
        focus = post_.lens.glass(z);
        if (hasGlass) {
            passes_ += indirect_.execute(scene.opaque, uint(scene.draws.size()) - scene.opaque);
            d_.mark("glassDepth");
        }
    }
    const bool readDepth = effects_.active() || post_.lens.active() || Post::scattering(scene.state, tlas);
    if (readDepth)
        d_.barrier(b.depth.Get(), D3D12_RESOURCE_STATE_DEPTH_WRITE, shaderRead);
    const auto effects = effects_.active() ? effects_.render(hdr, b.z.id(), focus, frame) : 0;
    if (focus.ptr)
        post_.lens.finishGlass();
    cmd->OMSetRenderTargets(1, &target, false, nullptr);
    d_.barrier(b.color.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, shaderRead);
    const auto post = post_.render(c, viewport, display, b.hdr.id(), b.z.id(), temporal_.reconstructed(), target,
                                   scene.state, tlas, continuous);
    if (continuous)
        coverage_.anticipate(temporal, tracing_);
    if (readDepth)
        d_.barrier(b.depth.Get(), shaderRead, D3D12_RESOURCE_STATE_DEPTH_WRITE);
    return passes_ + int(occlusion_.submissions()) + 1 + int(multi) + int(hasGlass && multi && temporal) + weather +
           water + int(temporal && (env.temporalAA || temporal_.reconstructed())) + int(temporal_.shutter().active()) +
           post + effects + (ambient_.active() ? 3 : 0) + int(reflections_.active() && tracing_) +
           int(refractions_.active() && tracing_);
}
Json Stage::stats() const {
    auto result = scene.stats();
    field_.stats(result);
    result["caustics"] = caustics_.stats();
    indirect_.stats(result);
    result["occlusion"] = occlusion_.stats();
    result["indirectPasses"] = passes_;
    result["samples"] = coverage_.samples();
    result["adaptiveShadowTaps"] = scene.state.rayBudget.x;
    result["materialPipelines"] = coverage_.materials();
    result["sampleBytes"] = coverage_.bytes();
    result["temporal"] = temporal_.stats();
    result["shutter"] = temporal_.shutter().stats();
    result["post"] = post_.stats();
    result["effects"] = effects_.stats();
    result["ocean"] = water_.stats();
    result["clouds"] = clouds_.stats();
    result["atmosphere"] = atmosphere_.stats();
    result["horizonOcclusion"] = ambient_.stats();
    result["reflections"] = reflections_.stats();
    result["refractions"] = refractions_.stats();
    result["hdr"] = true;
    result["clusters"] = grid_.stats(scene.state);
    result["shadowMethod"] = "dxr";
    uint shadows = 0, points = 0;
    for (const auto& light : scene.lights) {
        if (light.volume.x <= 0)
            continue;
        ++shadows;
        points += light.energy.w < -1.f;
    }
    result["shadowLights"] = shadows;
    result["pointShadows"] = points;
    if (tracing_)
        result["dxr"] = rays_->stats();
    if (buffers_)
        result["targetBytes"] = buffers_->bytes() + coverage_.bytes() + occlusion_.bytes() + clouds_.bytes() +
                                atmosphere_.bytes() + water_.bytes() + temporal_.bytes() + temporal_.shutter().bytes() +
                                post_.bytes() + ambient_.bytes() + reflections_.bytes() + refractions_.bytes() +
                                caustics_.bytes();
    return result;
}
} // namespace ifscape::render::dx12
