#include "effects.hpp"
#include "pipeline.hpp"
#include "rendering/ribbons.hpp"
#include "BillboardVS.dxil.hpp"
#include "StreamVS.dxil.hpp"
#include "RibbonVS.dxil.hpp"
#include "EffectsPS.dxil.hpp"
#include "EffectsFocusPS.dxil.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render::dx12 {
namespace {
Vec4 sheetBounds(const Particle& p, const Image& texture, float age) {
    if (!texture || (p.columns <= 1 && p.rows <= 1))
        return {0, 0, 1, 1};
    const int nx = std::clamp(p.columns, 1, 256), ny = std::clamp(p.rows, 1, 256);
    const int count = p.frames > 0 ? std::min(nx * ny, p.frames) : nx * ny;
    const auto phase = p.frameRate > 0 ? std::fmod(double(p.age) * p.frameRate, count) : double(age) * count;
    const int index = phase >= 0 && phase < count ? int(phase) : count - 1;
    const Vec2 scale(1.f / nx, 1.f / ny);
    if (texture->width < nx || texture->height < ny)
        throw std::runtime_error(p.texture + ": particle sheet grid is larger than the image");
    return Vec4(Vec2(index % nx, index / nx) * scale, scale);
}
} // namespace
void Effects::gather(const Context& c, bool fields, Presentation& display) {
    spans_.clear();
    billboards_.clear();
    additive_ = soft_ = animated_ = 0;
    if (c.trails.empty() && c.particles.empty() && !fields) {
        particles_.gather(c, images_, 0, false, display);
        return;
    }
    const auto& camera = display.camera;
    const Vec3 forward = forward_ = glm::normalize(camera.target - camera.eye);
    right_ = glm::normalize(glm::cross(forward, camera.up));
    up_ = glm::cross(right_, forward);
    const auto edge = [](const ribbons::Vertex& a, const ribbons::Vertex& b) {
        return Edge{Vec4(a.position, a.mode), Vec4(b.position, 0), a.color, b.color};
    };
    ribbons::build(c, forward, right_, [&](const auto& a, const auto& b, const auto& x, const auto& y) {
        spans_.push_back({edge(a, b), edge(x, y)});
    });
    for (const auto& p : c.particles) {
        if (!p.in3D || !p.model.empty() || p.life <= 0)
            continue;
        const float lag = display.rewind(p);
        const auto position = p.position - lag * p.velocity;
        const auto t = std::clamp((p.age - lag) / p.life, 0.f, 1.f);
        const auto size = glm::mix(p.size, p.endSize, t);
        const auto color = glm::mix(p.color, p.endColor, t);
        const float depth = glm::dot(position - camera.eye, forward);
        if (size <= 0 || color.a <= 0 || depth < camera.nearPlane || depth > camera.farPlane)
            continue;
        const Image texture = p.texture.empty() ? Image{} : images_.get(p.texture);
        const auto tint = radiance(Vec3(color)) * (p.glow > 0 ? p.glow : 1.f);
        billboards_.push_back(
            {Vec4(position, size), Vec4(tint, color.a), Vec4(p.velocity * p.stretch, glm::radians(p.rotation - lag * p.spin)),
             Vec4(texture ? float(texture->id()) : 0.f, p.glow, p.softDistance, depth), sheetBounds(p, texture, t)});
        additive_ += p.glow > 0;
        soft_ += p.softDistance > 0;
        animated_ += p.columns > 1 || p.rows > 1;
    }
    particles_.gather(c, images_, uint(billboards_.size()), fields, display);
    if (!particles_.active() && billboards_.size() > additive_)
        std::stable_sort(billboards_.begin(), billboards_.end(),
                         [](const auto& a, const auto& b) { return a.metadata.w > b.metadata.w; });
}
int Effects::render(CpuView hdr, uint depth, CpuView focus, GpuAddress frame) {
    static_assert(sizeof(Billboard) == 80 && sizeof(Span) == 128);
    auto* cmd = d_.cmd.Get();
    const CpuView targets[]{hdr, focus};
    const bool lens = focus.ptr != 0;
    cmd->OMSetRenderTargets(lens ? 2 : 1, targets, false, nullptr);
    const Vec4 basis[]{Vec4(right_, float(depth)), Vec4(up_, 0)};
    cmd->SetGraphicsRoot32BitConstants(1, 8, basis, 0);
    const auto draw = [&](auto& shaders, auto shaderVS, const auto& instances, bool stream = false) {
        if (!stream && instances.empty())
            return 0;
        auto& pass = shaders[lens];
        if (!pass) {
            Pass desc{shaderVS, lens ? shader(dxil_EffectsFocusPS) : shader(dxil_EffectsPS), hdrFormat,
                      Blend::Premultiplied};
            if (lens) {
                desc.second = DXGI_FORMAT_R32_FLOAT;
                desc.maxSecond = true;
            }
            pass = desc.build(d_);
        }
        const auto address = d_.put(instances);
        if (stream)
            particles_.build(frame, address, forward_);
        cmd->SetPipelineState(pass.Get());
        if (stream)
            particles_.draw();
        else {
            cmd->SetGraphicsRootShaderResourceView(9, address);
            cmd->DrawInstanced(6, uint(instances.size()), 0, 0);
        }
        return 1;
    };
    int calls = particles_.active() ? draw(sorted_, shader(dxil_StreamVS), billboards_, true)
                                    : draw(sprites_, shader(dxil_BillboardVS), billboards_);
    calls += draw(trails_, shader(dxil_RibbonVS), spans_);
    d_.mark("effects");
    return calls;
}
Json Effects::stats() const {
    Json result = {{"billboards", billboards_.size()},
                   {"additive", additive_},
                   {"soft", soft_},
                   {"sheets", animated_},
                   {"segments", spans_.size()},
                   {"uploadBytes", spans_.size() * sizeof(Span) + billboards_.size() * sizeof(Billboard)}};
    particles_.describe(result);
    return result;
}
} // namespace ifscape::render::dx12
