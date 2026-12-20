#include "atmosphere.hpp"
#include "pipeline.hpp"
#include "AirSunCS.dxil.hpp"
#include "AirMultiCS.dxil.hpp"
#include "AirViewCS.dxil.hpp"
#include "AirDiffuseCS.dxil.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::render::dx12 {
namespace {
#include "shaders/air_sizes.hlsli"
struct Table {
    Resource image;
    View input, output;
    size_t bytes;
    Table(Device& d, int width, int height, int depth = 1)
        : input(d), output(d), bytes(size_t(width) * height * depth * 8) {
        image = d.texture(hdrFormat, width, height, shaderRead, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS, 1, nullptr,
                          depth);
        d.gpu->CreateShaderResourceView(image.Get(), nullptr, input.cpu());
        d.gpu->CreateUnorderedAccessView(image.Get(), nullptr, nullptr, output.cpu());
    }
};
} // namespace

struct Atmosphere::Tables {
    Table sun, scatter, view, path, diffuse;
    explicit Tables(Device& d)
        : sun(d, AirSunWidth, AirSunHeight), scatter(d, AirMultiWidth, AirMultiHeight),
          view(d, AirAngles, AirRows, AirDepth), path(d, AirRows, AirSteps + 1),
          diffuse(d, AirDiffuseWidth, AirDiffuseHeight) {}
};

void Atmosphere::plan(SceneData& frame, const Environment& env) {
    frame.airLUT = uint4(0);
    frame.airScale = frame.airView = frame.airGas = Vec4(0);
    if (!env.atmosphere) {
        if (tables_)
            d_.retire(std::move(tables_));
        return;
    }
    const auto& air = *env.atmosphere;
    if (!light_)
        light_ = compute(d_, shader(dxil_AirSunCS));
    if (!scatter_)
        scatter_ = compute(d_, shader(dxil_AirMultiCS));
    if (!view_)
        view_ = compute(d_, shader(dxil_AirViewCS));
    if (!diffuse_)
        diffuse_ = compute(d_, shader(dxil_AirDiffuseCS));
    const bool cold = !tables_ || cancellations_ != d_.cancellations();
    if (!tables_)
        tables_ = std::make_shared<Tables>(d_);
    auto& t = *tables_;
    frame.airLUT = {t.sun.input.id(), t.scatter.input.id(), t.view.input.id(), t.path.input.id()};
    frame.airGas = {air.rayleigh, air.mie, air.ozone, air.anisotropy};
    frame.airScale = {.001f * air.scale, air.seaLevel, air.multipleScattering, air.skyLight};
    const float h = std::clamp((frame.eyeTime.y - air.seaLevel) * frame.airScale.x, .00001f, AtmosphereKm - .001f);
    const float limb = -std::sqrt(h * (2 * EarthKm + h)) / (EarthKm + h);
    frame.airView = {h, limb, std::asin(limb), float(t.diffuse.input.id())};

    // Changing the spectral power, compass bearing or the camera lens
    // doesn't change any table. A failed command list must never count
    // as a filled cache even if the next tick has the same parameters.
    const Vec4 key(h, frame.sunDir.y, air.anisotropy, air.multipleScattering);
    sunChanged_ = cold || density_ != Vec3(frame.airGas);
    scatterChanged_ = sunChanged_ || albedo_ != Vec3(frame.ground);
    viewChanged_ = scatterChanged_ || viewKey_ != key;
    density_ = Vec3(frame.airGas);
    albedo_ = Vec3(frame.ground);
    viewKey_ = key;
    cancellations_ = d_.cancellations();
}

void Atmosphere::render(GpuAddress frame) {
    if (!tables_ || !viewChanged_)
        return;
    auto& t = *tables_;
    const auto cmd = d_.cmd.Get();
    cmd->SetComputeRootConstantBufferView(0, frame);
    const auto run = [&](Pipeline& pipeline, Table& table, int x, int y, Table* extra = nullptr) {
        constexpr State write = D3D12_RESOURCE_STATE_UNORDERED_ACCESS;
        d_.barrier(table.image.Get(), shaderRead, write);
        if (extra)
            d_.barrier(extra->image.Get(), shaderRead, write);
        const uint params[] = {table.output.id(), extra ? extra->output.id() : 0};
        cmd->SetComputeRoot32BitConstants(1, 2, params, 0);
        cmd->SetPipelineState(pipeline.Get());
        cmd->Dispatch(x, y, 1);
        d_.barrier(table.image.Get(), write, shaderRead);
        if (extra)
            d_.barrier(extra->image.Get(), write, shaderRead);
    };
    if (sunChanged_)
        run(light_, t.sun, AirSunWidth / 8, AirSunHeight / 8);
    if (scatterChanged_)
        run(scatter_, t.scatter, AirMultiWidth, AirMultiHeight);
    run(view_, t.view, AirAngles / 8, AirRows / 8, &t.path);
    run(diffuse_, t.diffuse, AirDiffuseWidth / 8, AirDiffuseHeight / 8);
    d_.mark("atmosphere");
}
size_t Atmosphere::bytes() const {
    if (!tables_)
        return 0;
    const auto& t = *tables_;
    return t.sun.bytes + t.scatter.bytes + t.view.bytes + t.path.bytes + t.diffuse.bytes;
}
Json Atmosphere::stats() const {
    if (!tables_)
        return {{"enabled", false}};
    return {{"enabled", true},
            {"bytes", bytes()},
            {"altitudeKm", viewKey_.x},
            {"sunElevation", glm::degrees(std::asin(std::clamp(viewKey_.y, -1.f, 1.f)))},
            {"transmittanceUpdated", sunChanged_},
            {"multipleScatteringUpdated", scatterChanged_},
            {"viewUpdated", viewChanged_},
            {"view", {AirAngles, AirRows, AirSteps + 1}}};
}
} // namespace ifscape::render::dx12
