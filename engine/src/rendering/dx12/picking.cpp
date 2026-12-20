#include "picking.hpp"
#include "pipeline.hpp"
#include "rendering/pick_common.hpp"
#include "MeshVS.dxil.hpp"
#include "QuadVS.dxil.hpp"
#include "PickMeshPS.dxil.hpp"
#include "PickSpritePS.dxil.hpp"
#include "PickPointCS.dxil.hpp"
#include "PickBoundsCS.dxil.hpp"
#include <bit>
#include <cmath>
#include <unordered_map>

namespace ifscape::render::dx12 {
namespace {
constexpr int tileSide = 2048;
constexpr auto idFormat = DXGI_FORMAT_R32G32_UINT;
constexpr auto readState = D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE;
constexpr unsigned headerWords = 8;

Json faceNormal(uint code) {
    const float x = (int(code & 65535) - 32768) / 32767.f, y = (int(code >> 16) - 32768) / 32767.f;
    Vec3 n{x, y, 1 - std::abs(x) - std::abs(y)};
    if (n.z < 0) {
        n.x = std::copysign(1 - std::abs(y), x);
        n.y = std::copysign(1 - std::abs(x), y);
    }
    n = glm::normalize(n);
    return {n.x, n.y, n.z};
}

struct Palette {
    std::vector<const std::string*> names{nullptr};
    std::unordered_map<uint64_t, uint> meshes;
    std::map<const Sprite*, Vec3> sprites;

    explicit Palette(const Context& c) {
        for (const auto& [name, e] : c.world.entities()) {
            if (!e.visible || (!e.mesh && !e.sprite))
                continue;
            if (names.size() > 0xffffff)
                throw std::runtime_error("too many selectable entities");
            const uint key = uint(names.size());
            names.push_back(&name);
            if (e.mesh)
                meshes.emplace(e.instance, key);
            if (e.sprite)
                sprites.emplace(&*e.sprite, Vec3(key & 255, (key >> 8) & 255, key >> 16) / 255.f);
        }
    }
    GpuAddress owners(Device& d, const Scene* scene) const {
        std::vector<uint> ids{0}; // background
        if (scene) {
            ids.reserve(1 + scene->owners.size());
            for (const auto instance : scene->owners)
                ids.push_back(instance ? meshes.at(instance) : 0);
        }
        return d.put(ids);
    }
};

struct Geometry {
    GpuAddress frame{}, draws{}, bones{}, morphs{}, vertices{}, owners{};
    uint count{};
    void render(Device& d, Indirect& indirect, ID3D12PipelineState* pipeline, CpuView target, CpuView z) const {
        const auto cmd = d.cmd.Get();
        cmd->ClearDepthStencilView(z, D3D12_CLEAR_FLAG_DEPTH, 0, 0, 0, nullptr);
        cmd->OMSetRenderTargets(1, &target, false, &z);
        cmd->SetPipelineState(pipeline);
        cmd->SetGraphicsRootConstantBufferView(0, frame);
        cmd->SetGraphicsRootShaderResourceView(2, draws);
        cmd->SetGraphicsRootShaderResourceView(3, bones);
        cmd->SetGraphicsRootShaderResourceView(4, morphs);
        cmd->SetGraphicsRootShaderResourceView(5, indirect.visible());
        cmd->SetGraphicsRootShaderResourceView(8, owners);
        indirect.execute(0, count);
    }
    void overlay(Device& d, const Context& c, const QuadList& list, ID3D12PipelineState* pipeline,
                 CpuView target) const {
        const auto cmd = d.cmd.Get();
        cmd->OMSetRenderTargets(1, &target, false, nullptr);
        cmd->SetPipelineState(pipeline);
        const Vec2 scale{2.f / c.width, -2.f / c.height};
        cmd->SetGraphicsRoot32BitConstants(1, 2, &scale, 0);
        for (const auto& run : list.runs()) {
            const uint args[]{run.sheet.id, uint(run.sheet.nearest)};
            cmd->SetGraphicsRoot32BitConstants(1, 2, args, 2);
            cmd->SetGraphicsRootShaderResourceView(2, vertices + sizeof(QuadList::Vertex) * run.first);
            cmd->DrawInstanced(run.count, 1, 0, 0);
        }
    }
};

Pick decode(const Context& c, Viewport v, int px, int py, const Scene* scene, const Palette& palette,
            std::span<const uint> result) {
    Pick hit;
    const auto key = result[0], selected = result[2];
    if (selected) {
        const float sx = float(c.width) / v.width, sy = float(c.height) / v.height;
        hit.id = *palette.names.at(selected);
        hit.bounds = {result[3] * sx, result[4] * sy, (result[5] - result[3] + 1) * sx,
                      (result[6] - result[4] + 1) * sy};
        if (key & 0x80000000u) {
            hit.surface = locate(c, hit.id, v, px, py, nullptr);
        } else {
            const double z = std::bit_cast<float>(result[1]);
            const SurfaceDepth depth{scene->state.vp, z, 1 - z};
            hit.surface = locate(c, hit.id, v, px, py, &depth);
            if (!hit.surface.is_null()) {
                const auto& info = scene->surfaces.at(key - 1);
                hit.surface["usedModel"] = info.file;
                hit.surface["material"] = info.material;
                hit.surface["decalMask"] = scene->draws.at(key - 1).flags.y >> 16;
                if (result[7])
                    hit.surface["faceNormal"] = faceNormal(result[7]);
                if (!info.node.empty()) {
                    hit.surface["node"] = info.node;
                    hit.surface["nodeIndex"] = info.nodeIndex;
                }
            }
        }
    }
    if (result.size() > headerWords)
        appendCoverage(hit, palette.names, result.subspan(headerWords));
    return hit;
}
} // namespace

Picking::Picking(Device& d)
    : d_(d), indirect_(d),
      mesh_(Pass{shader(dxil_MeshVS), shader(dxil_PickMeshPS), idFormat, Blend::Opaque, Depth::ReverseWrite}.build(d)),
      sprite_(Pass{shader(dxil_QuadVS), shader(dxil_PickSpritePS), idFormat}.build(d)),
      point_(compute(d, shader(dxil_PickPointCS))), bounds_(compute(d, shader(dxil_PickBoundsCS))) {
}

Picking::Tile::Tile(Device& d, int w, int h) : width(w), height(h), view(d), z(d) {
    constexpr D3D12_CLEAR_VALUE empty{idFormat, {}};
    pixels = d.texture(idFormat, w, h, readState, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET, 1, &empty);
    D3D12_CLEAR_VALUE clear{};
    clear.Format = depthFormat;
    depth = d.texture(DXGI_FORMAT_R32_TYPELESS, w, h, D3D12_RESOURCE_STATE_DEPTH_WRITE,
                      D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL, 1, &clear);
    rtv.init(d.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1);
    dsv.init(d.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_DSV, 1);
    d.gpu->CreateRenderTargetView(pixels.Get(), nullptr, rtv.cpu(0));
    d.gpu->CreateShaderResourceView(pixels.Get(), nullptr, view.cpu());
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

void Picking::beginResults(size_t bytes) {
    if (bytes > capacity_) {
        const auto size = std::bit_ceil(std::max<size_t>(4096, bytes));
        auto next = d_.buffer(size, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
        cpu_ = d_.buffer(size, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_FLAG_NONE, D3D12_HEAP_TYPE_READBACK);
        output_ = std::move(next);
        capacity_ = size;
    }
    const auto initial = d_.upload(bytes, 16);
    std::memset(initial.data, 0, bytes);
    // The min coordinates begin at UINT_MAX; all other counters start at zero.
    std::memset(initial.data + 3 * sizeof(uint), 0xff, 2 * sizeof(uint));
    d_.cmd->CopyBufferRegion(output_.Get(), 0, initial.buffer, initial.offset, bytes);
    d_.barrier(output_.Get(), D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    d_.cmd->SetComputeRootUnorderedAccessView(10, output_->GetGPUVirtualAddress());
}

Json Picking::stats() const {
    const int w = tile_ ? tile_->width : 0, h = tile_ ? tile_->height : 0;
    return {{"tile", {w, h}},
            {"targetBytes", w * h * 12},
            {"readbackCapacity", capacity_},
            {"readbackBytes", transferred_}};
}

Pick Picking::run(CommandBatch& batch, const Context& c, Viewport v, Vec2 point, std::optional<Rect> area, Scene* scene,
                  QuadList& list) {
    const Palette palette(c);
    transferred_ = 0;
    if (palette.names.size() == 1) {
        batch.finish();
        return {};
    }
    Geometry geometry;
    if (scene) {
        scene->gather(c, v, false);
        geometry.count = uint(scene->draws.size());
        if (geometry.count) {
            geometry.frame = d_.constant(scene->state);
            geometry.draws = d_.put(scene->draws);
            geometry.bones = d_.put(scene->bones);
            geometry.morphs = d_.put(scene->shapes);
            indirect_.build(*scene, geometry.frame, geometry.draws);
        }
    }
    geometry.owners = palette.owners(d_, scene);
    if (!palette.sprites.empty()) {
        list.pick(c, palette.sprites);
        geometry.vertices = d_.put(list.vertices());
    }
    const int tw = std::min(v.width, tileSide), th = std::min(v.height, tileSide);
    if (!tile_ || tile_->width != tw || tile_->height != th)
        tile_ = std::make_unique<Tile>(d_, tw, th);
    const auto& tile = *tile_;
    const int px = samplePixel(point.x, v.width, c.width), py = samplePixel(point.y, v.height, c.height);
    const int cols = (v.width - 1) / tw + 1, rows = (v.height - 1) / th + 1;
    const int first = py / th * cols + px / tw;
    // First tile contains the queried point. Every subsequent tile adds
    // visible pixels to the same entity's bounds with no CPU synchronization.
    std::vector<uint> result(headerWords + (area ? palette.names.size() : 0));
    const auto bytes = result.size() * sizeof(uint);
    beginResults(bytes);
    const auto cmd = d_.cmd.Get();
    cmd->SetComputeRootShaderResourceView(2, geometry.owners);
    const auto target = tile.rtv.cpu(0);
    constexpr float empty[4]{};
    uint4 region(0);
    if (area) {
        const float sx = float(c.width) / v.width, sy = float(c.height) / v.height;
        const auto edge = [](float x, float step) { return uint(std::ceil(x / step - .5f)); };
        region = {edge(area->x, sx), edge(area->y, sy), edge(area->x + area->w, sx), edge(area->y + area->h, sy)};
    }
    for (int i = 0; i < cols * rows; ++i) {
        const int index = (first + i) % (cols * rows);
        const int x = index % cols * tw, y = index / cols * th;
        const int w = std::min(tw, v.width - x), h = std::min(th, v.height - y);
        d_.barrier(tile.pixels.Get(), readState, D3D12_RESOURCE_STATE_RENDER_TARGET);
        const D3D12_VIEWPORT view{-float(x), -float(y), float(v.width), float(v.height), 0, 1};
        const D3D12_RECT scissor{0, 0, w, h};
        cmd->RSSetViewports(1, &view);
        cmd->RSSetScissorRects(1, &scissor);
        cmd->ClearRenderTargetView(target, empty, 0, nullptr);
        if (geometry.count)
            geometry.render(d_, indirect_, mesh_.Get(), target, tile.dsv.cpu(0));
        if (geometry.vertices)
            geometry.overlay(d_, c, list, sprite_.Get(), target);
        cmd->OMSetRenderTargets(0, nullptr, false, nullptr);
        d_.barrier(tile.pixels.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, readState);
        const uint args[]{uint(x),  uint(y),  uint(w),        uint(h),       region.x,      region.y,
                          region.z, region.w, tile.view.id(), uint(px % tw), uint(py % th), tile.z.id()};
        cmd->SetComputeRoot32BitConstants(1, UINT(std::size(args)), args, 0);
        if (i == 0) {
            d_.barrier(tile.depth.Get(), D3D12_RESOURCE_STATE_DEPTH_WRITE, readState);
            cmd->SetPipelineState(point_.Get());
            cmd->Dispatch(1, 1, 1);
            d_.barrier(tile.depth.Get(), readState, D3D12_RESOURCE_STATE_DEPTH_WRITE);
            d_.uav(output_.Get());
        }
        cmd->SetPipelineState(bounds_.Get());
        cmd->Dispatch((w + 7) / 8, (h + 7) / 8, 1);
    }
    d_.barrier(output_.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE);
    cmd->CopyBufferRegion(cpu_.Get(), 0, output_.Get(), 0, bytes);
    batch.finish(true);
    D3D12_RANGE range{0, bytes}, noWrites{};
    void* mapped{};
    check(cpu_->Map(0, &range, &mapped), "map visible selection");
    std::memcpy(result.data(), mapped, bytes);
    cpu_->Unmap(0, &noWrites);
    transferred_ = bytes;
    return decode(c, v, px, py, scene, palette, result);
}
} // namespace ifscape::render::dx12
