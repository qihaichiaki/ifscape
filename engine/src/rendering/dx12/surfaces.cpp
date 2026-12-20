#include "stage.hpp"
#include "pipeline.hpp"
#include "SurfacesVS.dxil.hpp"
#include "SurfacesPS.dxil.hpp"
#include "RaySurfacesPS.dxil.hpp"
#include <unordered_map>
#include <cmath>

namespace ifscape::render::dx12 {
namespace {
constexpr DXGI_FORMAT formats[]{
    DXGI_FORMAT_R32G32_UINT, DXGI_FORMAT_R32G32_FLOAT, hdrFormat, hdrFormat, hdrFormat, hdrFormat, hdrFormat,
    DXGI_FORMAT_R32G32_FLOAT};
constexpr size_t planes = std::size(formats);
using Footprint = D3D12_PLACED_SUBRESOURCE_FOOTPRINT;

Json cameraData(const SceneData& scene) {
    const auto inverse = glm::transpose(scene.inverseVP);
    Json rows = Json::array();
    for (int i = 0; i < 4; ++i) {
        const auto& r = inverse[i];
        rows.push_back({r.x, r.y, r.z, r.w});
    }
    return {{"inverseVP", std::move(rows)},
            {"eye", {scene.eyeTime.x, scene.eyeTime.y, scene.eyeTime.z}},
            {"jitter", {scene.raster.z, scene.raster.w}},
            {"clip", {scene.lens.x, scene.lens.y}},
            {"ortho", bool(scene.ground.w)}};
}

Json visibleSurfaces(const Context& c, const Scene& scene, const Footprint& ids, const uint8_t* readback, bool sparse) {
    const auto& dim = ids.Footprint;
    std::vector<uint> counts(scene.opaque + 1);
    for (uint y = 0; y < dim.Height; ++y) {
        const auto* row = reinterpret_cast<const uint*>(readback + ids.Offset + size_t(y) * dim.RowPitch);
        for (uint x = 0; x < dim.Width; ++x)
            ++counts.at(row[2 * x]);
    }
    struct Owner {
        const std::string* name;
        const Mesh* mesh;
    };
    std::unordered_map<uint64_t, Owner> owners;
    for (const auto& [name, e] : c.world.entities())
        if (e.mesh && e.visible)
            owners.emplace(e.instance, Owner{&name, &*e.mesh});
    Json result = Json::array();
    for (uint i = 0; i < scene.opaque; ++i) {
        if (!counts[i + 1])
            continue;
        const auto& surface = scene.surfaces.at(i);
        const auto& item = scene.draws[i];
        Json row{{"id", i + 1},
                 {"model", surface.file},
                 {"node", surface.node},
                 {"nodeIndex", surface.nodeIndex},
                 {"material", surface.material},
                 {"triangles", item.geometry.w / 3},
                 {"unlit", bool(item.flags.y & Unlit)},
                 {"skinned", item.flags.z != NoOffset},
                 {"receiveShadow", bool(item.flags.y & ReceiveShadow)},
                 {"decalMask", item.flags.y >> 16},
                 {"terrain", bool(item.flags.y & Terrain)},
                 {"cutoff", item.properties.x}};
        if (!sparse)
            row["pixels"] = counts[i + 1];
        const Mesh* mesh{};
        if (auto owner = owners.find(scene.owners[i]); owner != owners.end()) {
            row["entity"] = *owner->second.name;
            mesh = owner->second.mesh;
            if (!mesh->instances.empty())
                row["instances"] = mesh->instances;
        }
        row["maps"] = surface.maps(mesh);
        if (item.finish) {
            const auto& f = scene.finishes.at(item.finish - 1);
            row["finish"] = {{"ior", f.brush.w},
                             {"refraction", f.refraction},
                             {"thickness", f.thickness},
                             {"attenuationColor", {f.absorption.x, f.absorption.y, f.absorption.z}},
                             {"sheenColor", {f.sheen.x, f.sheen.y, f.sheen.z}},
                             {"sheenRoughness", f.sheen.w},
                             {"attenuationDistance", f.absorption.w},
                             {"clearcoat", f.coat.x},
                             {"clearcoatRoughness", f.coat.y},
                             {"clearcoatNormalScale", f.coat.z},
                             {"anisotropy", f.brush.x},
                             {"anisotropyRotation", std::atan2(f.brush.z, f.brush.y)}};
            if (item.flags.y & Illustrated) {
                auto& finish = row["finish"];
                finish["shading"] = shadingNames.at(f.illustration.x);
                // As on the other diagnostic planes, RGB values are scene-linear.
                finish["shadeColor"] = {f.shade.x, f.shade.y, f.shade.z, f.shade.w};
                finish["inkColor"] = {f.ink.x, f.ink.y, f.ink.z, f.ink.w};
                finish["shadeThreshold"] = f.ramp.x;
                finish["shadeSoftness"] = f.ramp.y;
                finish["highlight"] = f.ramp.z;
                finish["rimLight"] = f.ramp.w;
                finish["inkWidth"] = f.accents.x;
                finish["matcapStrength"] = f.accents.y;
                finish["shadowStart"] = f.accents.z;
            }
        }
        result.push_back(std::move(row));
    }
    return result;
}

Json visibleDecals(const Context& c, const Scene& scene, const Footprint& depth, const uint8_t* readback) {
    const auto& dim = depth.Footprint;
    std::vector<uint8_t> visible(scene.decals.names.size() + 1);
    for (uint y = 0; y < dim.Height; ++y) {
        const auto* row = reinterpret_cast<const float*>(readback + depth.Offset + size_t(y) * dim.RowPitch);
        for (uint x = 0; x < dim.Width; ++x)
            visible.at(uint(row[2 * x + 1])) = 1;
    }
    Json result = Json::object();
    for (size_t i = 1; i < visible.size(); ++i) {
        if (!visible[i])
            continue;
        const auto& name = scene.decals.names[i - 1];
        const auto& decal = *c.world.entities().at(name).decal;
        Json row{{"entity", name}, {"mask", decal.mask}, {"priority", decal.priority}};
        if (!decal.texture.empty())
            row["texture"] = decal.texture;
        if (!decal.normalMap.empty())
            row["normalMap"] = decal.normalMap;
        if (!decal.orm.empty())
            row["orm"] = decal.orm;
        result[std::to_string(i)] = std::move(row);
    }
    return result;
}
} // namespace

struct Stage::SurfaceFrame {
    Graphics::SurfacePoints points;
    std::vector<std::array<int, 2>> source;
    int displayWidth{}, displayHeight{};
    Heap colors, z;
    Resource depth, readback;
    std::array<Resource, planes> images;
    std::array<Footprint, planes> layout{};
    size_t length{};
    void publish(const Context& c, const Scene& scene, const Graphics::SurfaceSink& sink) const {
        Json info{{"schema", "ifscape.surfaces/2"}, {"draws", Json::array()}, {"planes", Json::array()}};
        if (!readback) {
            sink(info, {});
            return;
        }
        info["camera"] = cameraData(scene.state);
        if (displayWidth != scene.state.screen.x || displayHeight != scene.state.screen.y) {
            info["camera"]["rasterSize"] = {int(scene.state.screen.x), int(scene.state.screen.y)};
            if (!points.empty())
                info["sourcePixels"] = source;
        }
        for (const auto& f : layout)
            info["planes"].push_back({f.Offset, f.Footprint.RowPitch});
        const D3D12_RANGE range{0, length};
        void* raw{};
        check(readback->Map(0, &range, &raw), "read back surface planes");
        struct Unmap {
            ID3D12Resource* target;
            ~Unmap() {
                const D3D12_RANGE none{};
                target->Unmap(0, &none);
            }
        } unmap{readback.Get()};
        const auto* bytes = static_cast<const uint8_t*>(raw);
        info["draws"] = visibleSurfaces(c, scene, layout[0], bytes, !points.empty());
        if (!scene.decals.names.empty())
            info["decals"] = visibleDecals(c, scene, layout[1], bytes);
        sink(info, {bytes, length});
    }
};

void Stage::recordSurfaces(int w, int h) {
    if (w <= 0 || h <= 0 || (analysis_->points.empty() && uint64_t(w) * h > 9 * 1024 * 1024) ||
        scene.state.raster.x != 0 || scene.state.raster.y != 0 || scene.state.screen.x != w ||
        scene.state.screen.y != h)
        throw std::runtime_error("Use a game-size surface capture of up to nine megapixels");
    auto& pipeline = layers_[tracing_ ? 1 : 0];
    if (!pipeline)
        pipeline = Pass{shader(dxil_SurfacesVS), tracing_ ? shader(dxil_RaySurfacesPS) : shader(dxil_SurfacesPS),
                        formats[0], Blend::Opaque, Depth::ReverseWrite}
                       .build(d_, formats);
    auto& frame = *analysis_;
    const int gameWidth = w, gameHeight = h;
    if (!frame.points.empty()) {
        w = 2 * int(frame.points.size());
        h = 2;
    }
    frame.colors.init(d_.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_RTV, UINT(planes));
    frame.z.init(d_.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_DSV, 1);
    const auto cmd = d_.cmd.Get();
    const auto z = frame.z.cpu(0);
    D3D12_CLEAR_VALUE clear{};
    clear.Format = depthFormat;
    frame.depth = d_.texture(depthFormat, w, h, D3D12_RESOURCE_STATE_DEPTH_WRITE,
                             D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL, 1, &clear);
    d_.gpu->CreateDepthStencilView(frame.depth.Get(), nullptr, z);
    cmd->ClearDepthStencilView(z, D3D12_CLEAR_FLAG_DEPTH, 0, 0, 0, nullptr);
    for (unsigned i = 0; i < planes; ++i) {
        auto& image = frame.images[i];
        clear.Format = formats[i];
        image = d_.texture(formats[i], w, h, D3D12_RESOURCE_STATE_RENDER_TARGET,
                           D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET, 1, &clear);
        const auto rtv = frame.colors.cpu(i);
        d_.gpu->CreateRenderTargetView(image.Get(), nullptr, rtv);
        cmd->ClearRenderTargetView(rtv, clear.Color, 0, nullptr);
        const auto desc = image->GetDesc();
        auto& f = frame.layout[i];
        d_.gpu->GetCopyableFootprints(&desc, 0, 1, frame.length, &f, nullptr, nullptr, nullptr);
        frame.length = (f.Offset + size_t(h) * f.Footprint.RowPitch + 511) & ~size_t(511);
    }
    const auto first = frame.colors.cpu(0);
    cmd->OMSetRenderTargets(UINT(planes), &first, true, &z);
    cmd->SetPipelineState(pipeline.Get());
    if (frame.points.empty()) {
        const int zero[2]{};
        cmd->SetGraphicsRoot32BitConstants(1, 2, zero, 2);
        indirect_.execute(0, scene.opaque);
    } else {
        // Keep the original derivative quad at each pixel. Translate the
        // viewport by an even number of pixels so its four lanes, mip
        // selection and normal reconstruction agree with the full pass.
        for (int i = 0; i < int(frame.points.size()); ++i) {
            auto [x, y] = frame.points[i];
            if (frame.displayWidth != gameWidth || frame.displayHeight != gameHeight) {
                const auto sample = [](int p, int display, int size, float jitter) {
                    return std::clamp(int(std::floor((p + .5) * size / display + jitter)), 0, size - 1);
                };
                x = sample(x, frame.displayWidth, gameWidth, scene.state.raster.z);
                y = sample(y, frame.displayHeight, gameHeight, scene.state.raster.w);
                frame.source.push_back({x, y});
            }
            const int origin[]{(x & ~1) - 2 * i, y & ~1};
            const D3D12_VIEWPORT view{-float(origin[0]), -float(origin[1]), float(gameWidth), float(gameHeight), 0, 1};
            const D3D12_RECT clip{2 * i, 0, 2 * i + 2, 2};
            cmd->RSSetViewports(1, &view);
            cmd->RSSetScissorRects(1, &clip);
            cmd->SetGraphicsRoot32BitConstants(1, 2, origin, 2);
            indirect_.execute(0, scene.opaque);
        }
        d_.viewport({0, 0, gameWidth, gameHeight});
    }
    cmd->OMSetRenderTargets(0, nullptr, false, nullptr);
    frame.readback =
        d_.buffer(frame.length, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_FLAG_NONE, D3D12_HEAP_TYPE_READBACK);
    for (unsigned i = 0; i < planes; ++i) {
        auto* image = frame.images[i].Get();
        d_.barrier(image, D3D12_RESOURCE_STATE_RENDER_TARGET, D3D12_RESOURCE_STATE_COPY_SOURCE);
        D3D12_TEXTURE_COPY_LOCATION src{}, dst{};
        src.pResource = image;
        src.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
        dst.pResource = frame.readback.Get();
        dst.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
        dst.PlacedFootprint = frame.layout[i];
        cmd->CopyTextureRegion(&dst, 0, 0, 0, &src, nullptr);
    }
}

void Stage::analyze(const Context& c, Graphics::SurfacePoints points, const std::function<void()>& submit,
                    const Graphics::SurfaceSink& sink) {
    SurfaceFrame frame;
    frame.points = points;
    frame.displayWidth = c.width;
    frame.displayHeight = c.height;
    analysis_ = &frame;
    try {
        submit();
    } catch (...) {
        analysis_ = nullptr;
        throw;
    }
    analysis_ = nullptr;
    // The game-only draw waits for its direct queue fence before returning.
    frame.publish(c, scene, sink);
}
} // namespace ifscape::render::dx12
