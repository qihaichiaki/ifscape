#include "water.hpp"
#include "pipeline.hpp"
#include "scene/swell.hpp"
#include "rendering/frame_data.hpp"
#include "SeaVS.dxil.hpp"
#include "SeaPS.dxil.hpp"
#include "SeaMotionPS.dxil.hpp"
#include "SolidSeaPS.dxil.hpp"
#include "SolidSeaMotionPS.dxil.hpp"
#include "SeaSkyPS.dxil.hpp"
#include "SeaSkyMotionPS.dxil.hpp"
#include "SeaShadePS.dxil.hpp"
#include <cmath>

namespace ifscape::render::dx12 {
namespace {
constexpr uint sides = 512, bands = 224, count = sides * bands * 6;
constexpr uint poolBands = 88, poolCount = sides * poolBands * 6;
constexpr auto sunFormat = DXGI_FORMAT_R16G16_FLOAT;
struct WaterFrame {
    Vec4 grid, tide, deep, shallow, foam, style;
    Vec4 wave[4], prior[4];
    Vec4 basin, rings[12], heights[3];
};
static_assert(sizeof(WaterFrame) == 30 * 16 && Ocean::maxRipples == 12);
std::shared_ptr<RawBuffer> rings(Device& d) {
    std::vector<uint> indices;
    indices.reserve(count);
    for (uint ring = 0; ring < bands; ++ring) {
        for (uint i = 0; i < sides; ++i) {
            const auto a = ring * sides + i, b = ring * sides + (i + 1) % sides;
            indices.insert(indices.end(), {a, b, a + sides, b, b + sides, a + sides});
        }
    }
    auto result = std::make_shared<RawBuffer>(d, count * sizeof(uint));
    result->append(d, indices.data(), count * sizeof(uint));
    result->finish(d);
    return result;
}
} // namespace
Water::Sun::Sun(Device& d, int w, int h) : light(d, w, h, sunFormat) {
    D3D12_CLEAR_VALUE clear{};
    clear.Format = depthFormat;
    depth = d.texture(depthFormat, w, h, D3D12_RESOURCE_STATE_DEPTH_WRITE, D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL, 1,
                      &clear);
    dsv.init(d.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_DSV, 1);
    d.gpu->CreateDepthStencilView(depth.Get(), nullptr, dsv.cpu(0));
}
int Water::draw(Device& d, const Context& c, const Scene& source, bool traced, Viewport rect, CpuView hdr,
                CpuView velocity, CpuView z, uint samples) {
    const auto& frame = source.state;
    const double time = source.display.time;
    const bool motion = velocity.ptr != 0;
    active_ = bool(c.world.ocean);
    poolCount_ = impulseCount_ = 0;
    traced_ = active_ && traced;
    motion_ = active_ && motion;
    const bool soft = traced_ && frame.sunLight.w > 0 && c.world.environment.intensity > 0 &&
                      frame.sunDir.w * frame.traceSettings.x > .0005f;
    if (!soft && sun_)
        d.retire(std::move(sun_));
    if (!active_) {
        if (grid_)
            d.retire(std::move(grid_));
        return 0;
    }
    if (!grid_)
        grid_ = rings(d);
    const bool glass = frame.transmitted.w > 0;
    auto& pass = passes_[samples / 2][traced ? (glass ? 2 : 1) : 0][motion];
    if (!pass) {
        const auto pixels = !traced ? (motion ? shader(dxil_SeaSkyMotionPS) : shader(dxil_SeaSkyPS))
                            : glass ? (motion ? shader(dxil_SeaMotionPS) : shader(dxil_SeaPS))
                                    : (motion ? shader(dxil_SolidSeaMotionPS) : shader(dxil_SolidSeaPS));
        Pass desc{shader(dxil_SeaVS), pixels, hdrFormat, Blend::Opaque, Depth::ReverseWrite};
        desc.samples = samples;
        if (motion)
            desc.second = hdrFormat;
        pass = desc.build(d);
    }
    const Ocean& sea = *c.world.ocean;
    const auto& eye = source.display.camera;
    const auto aspect = float(c.width) / c.height;
    const float diagonal = std::sqrt(1 + aspect * aspect);
    const float half = eye.ortho ? .5f * eye.height : eye.farPlane * std::tan(.5f * glm::radians(eye.fov));
    const float reach = std::hypot(eye.farPlane, half * diagonal) * 1.01f;
    WaterFrame data{};
    data.grid = {sides, bands, std::log2(1 + reach / 6), 0};
    data.style = {sea.waveBands, 0, 0, 0};
    data.tide = {sea.height, sea.waveHeight, sea.waveScale, float(time * sea.speed)};
    data.deep = Vec4(radiance(Vec3(sea.deep)), sea.clarity);
    data.shallow = Vec4(radiance(Vec3(sea.shallow)), sea.foamWidth);
    data.foam = Vec4(radiance(Vec3(sea.foam)), sea.reflection);
    auto* cmd = d.cmd.Get();
    const D3D12_INDEX_BUFFER_VIEW ib{grid_->data->GetGPUVirtualAddress(), count * sizeof(uint), DXGI_FORMAT_R32_UINT};
    cmd->IASetIndexBuffer(&ib);
    if (soft) {
        if (!shade_)
            shade_ =
                Pass{shader(dxil_SeaVS), shader(dxil_SeaShadePS), sunFormat, Blend::Opaque, Depth::ReverseWrite}.build(
                    d);
        const int w = (rect.width + 3) / 4, h = (rect.height + 3) / 4;
        if (!sun_ || sun_->light.width != w || sun_->light.height != h) {
            auto image = std::make_shared<Sun>(d, w, h);
            d.retire(std::move(sun_));
            sun_ = std::move(image);
        }
        data.grid.w = float(sun_->light.view.id());
    }
    std::array<WaterFrame, Ocean::maxPools + 1> sheets{};
    const auto pools = uint(std::min(sea.pools.size(), Ocean::maxPools));
    for (uint i = 0; i <= pools; ++i) {
        const WaterPool* pool = i ? &sea.pools[i - 1] : nullptr;
        if (pool) {
            // Conservative elliptical support function with a vertical margin
            // for simultaneous waves and impulses. Keep source IDs for ripples.
            float margin = 1.07f * pool->waveHeight;
            for (const auto& r : sea.ripples)
                if (r.pool == i)
                    margin += r.amplitude;
            bool outside = false;
            for (const auto& plane : frame.planes) {
                const float extent = std::hypot(plane.x * pool->radii.x, plane.z * pool->radii.y);
                if (glm::dot(plane, Vec4(pool->center, 1)) + extent + std::abs(plane.y) * margin < -.01f) {
                    outside = true;
                    break;
                }
            }
            if (outside)
                continue;
            ++poolCount_;
        }
        auto& surface = sheets[poolCount_];
        surface = data;
        if (pool) {
            surface.basin = {pool->center.x, pool->center.z, pool->radii.x, pool->radii.y};
            surface.grid.y = float(poolBands);
            surface.tide = {pool->center.y, pool->waveHeight, pool->waveScale, data.tide.w};
            surface.deep.w = pool->clarity;
            surface.shallow.w = pool->foamWidth;
        }
        const auto waves = scene::spectrum(sea, time, pool);
        const auto old = scene::spectrum(sea, frame.previousWind.z, pool);
        for (size_t j = 0; j < waves.size(); ++j) {
            surface.wave[j] = waves[j].field;
            surface.prior[j] = old[j].field;
        }
        uint n = 0;
        for (const auto& r : sea.ripples) {
            const float age = float(time - r.start);
            if (r.pool != i || age < 0 || age >= WaterRipple::lifetime || n >= Ocean::maxRipples)
                continue;
            surface.rings[n] = Vec4(r.center, age, r.speed);
            surface.heights[n / 4][n % 4] = r.amplitude;
            ++n;
        }
        surface.style.y = float(n);
        impulseCount_ += n;
    }
    const auto start = d.put(std::span<const WaterFrame>(sheets.data(), poolCount_ + 1));
    const auto drawSheets = [&] {
        for (uint i = 0; i <= poolCount_; ++i) {
            cmd->SetGraphicsRootShaderResourceView(15, start + i * sizeof(WaterFrame));
            cmd->DrawIndexedInstanced(i ? poolCount : count, 1, 0, 0, 0);
        }
    };
    if (sun_) {
        const auto mask = sun_->light.write(d);
        const auto dz = sun_->dsv.cpu(0);
        d.viewport({0, 0, sun_->light.width, sun_->light.height});
        constexpr float black[4]{};
        cmd->ClearRenderTargetView(mask, black, 0, nullptr);
        cmd->ClearDepthStencilView(dz, D3D12_CLEAR_FLAG_DEPTH, 0, 0, 0, nullptr);
        cmd->OMSetRenderTargets(1, &mask, false, &dz);
        cmd->SetPipelineState(shade_.Get());
        drawSheets();
        sun_->light.read(d);
        const CpuView targets[]{hdr, velocity};
        cmd->OMSetRenderTargets(motion ? 2 : 1, targets, false, &z);
        d.viewport(rect);
        d.mark("oceanSun");
    }
    cmd->SetPipelineState(pass.Get());
    drawSheets();
    d.mark("ocean");
    return (1 + int(soft)) * int(poolCount_ + 1);
}
Json Water::stats() const {
    return {{"enabled", active_},
            {"rayTracing", traced_},
            {"motion", motion_},
            {"pools", poolCount_},
            {"ripples", impulseCount_},
            {"triangles", active_ ? (count + poolCount * poolCount_) / 3 : 0},
            {"indexBytes", grid_ ? grid_->capacity : 0},
            {"shadowBytes", bytes()}};
}
} // namespace ifscape::render::dx12
