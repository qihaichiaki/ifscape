#include "scene.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape::render::dx12 {
RawBuffer::RawBuffer(Device& d, size_t size) : view(d), capacity((size + 15) & ~size_t(15)) {
    if (!size || capacity > UINT32_MAX)
        throw std::runtime_error("D3D12 invalid geometry size");
    data = d.buffer(capacity, D3D12_RESOURCE_STATE_COMMON);
    D3D12_SHADER_RESOURCE_VIEW_DESC desc{};
    desc.Format = DXGI_FORMAT_R32_TYPELESS;
    desc.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    desc.ViewDimension = D3D12_SRV_DIMENSION_BUFFER;
    desc.Buffer.NumElements = UINT(capacity / 4);
    desc.Buffer.Flags = D3D12_BUFFER_SRV_FLAG_RAW;
    d.gpu->CreateShaderResourceView(data.Get(), &desc, view.cpu());
}
unsigned RawBuffer::append(Device& d, const void* src, size_t size) {
    auto block = d.upload(size, 16);
    const size_t offset = used;
    used += (size + 15) & ~size_t(15);
    if (used > capacity)
        throw std::runtime_error("D3D12 geometry upload exceeds page");
    std::memcpy(block.data, src, size);
    d.cmd->CopyBufferRegion(data.Get(), offset, block.buffer, block.offset, size);
    return unsigned(offset);
}
void RawBuffer::finish(Device& d) {
    d.barrier(data.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead | D3D12_RESOURCE_STATE_INDEX_BUFFER);
}
void Section::bind(const RawBuffer& page, unsigned v, unsigned i, unsigned vertices) {
    const auto address = page.data->GetGPUVirtualAddress() + i;
    vertexCount = vertices;
    geometry = uint4(page.view.id(), v, i, uint(count));
    indexView = uint4(uint(address), uint(address >> 32), uint(count) * 4, uint(DXGI_FORMAT_R32_UINT));
}
std::shared_ptr<RawBuffer> Images::upload(const PackedGeometry& payload) {
    if (payload.data.empty())
        return {};
    auto& entry = geometry_[payload.key];
    if (auto known = entry.lock())
        return known;
    auto page = std::make_shared<RawBuffer>(d_, payload.data.size());
    page->append(d_, payload.data.data(), payload.data.size());
    page->finish(d_);
    entry = page;
    return page;
}
Model::Model(Assets& assets, Images& images, const std::string& path) {
#ifdef IFSCAPE_DEV
    file = path;
#endif
    PackedGeometry payload;
    decodeModel(assets, path, *this,
                [&](MeshPart&& base, MaterialSource&& material, std::span<const MeshVertex> vertices,
                    std::span<const uint32_t> indices, std::span<const uint8_t> clusters) {
                    payload.add(vertices, indices, clusters);
                    auto& part = sections.emplace_back();
                    static_cast<MeshPart&>(part) = std::move(base);
                    auto& dst = part.material;
                    static_cast<Surface&>(dst) = std::move(material);
                    dst.base = images.map(material.base);
                    dst.metalRough = images.map(material.metalRough);
                    dst.normal = images.map(material.normal);
                    dst.occlusion = images.map(material.occlusion);
                    dst.glow = images.map(material.glow);
                    dst.coatWeight = images.map(material.coatWeight);
                    dst.coatRoughness = images.map(material.coatRoughness);
                    dst.coatNormal = images.map(material.coatNormal);
                    dst.brush = images.map(material.brush);
                    dst.refractWeight = images.map(material.refractWeight);
                    dst.fiberColor = images.map(material.fiberColor);
                    dst.fiberRoughness = images.map(material.fiberRoughness);
#ifdef IFSCAPE_DEV
                    part.sources = {material.base.key,          material.metalRough.key, material.normal.key,
                                    material.occlusion.key,     material.glow.key,       material.coatWeight.key,
                                    material.coatRoughness.key, material.coatNormal.key, material.brush.key,
                                    material.refractWeight.key, material.fiberColor.key, material.fiberRoughness.key};
#endif
                });
    payload.seal();
    page = images.upload(payload);
    bind(payload);
}
void Model::bind(const PackedGeometry& payload) {
    for (size_t i = 0; i < sections.size(); ++i) {
        const auto& part = payload.ranges[i];
        sections[i].bind(*page, part.vertexStart, part.indexStart, part.vertices);
        sections[i].clusterStart = part.clusterStart;
        sections[i].clusterCount = part.clusterCount;
        sections[i].clusterCommands = part.clusterCommands;
        sections[i].clusterBytes = part.clusterBytes;
    }
}
Instances::Instances(Device& d, std::span<const Mat4> records)
    : buffer(d, records.size_bytes()), count(uint(records.size())) {
    // One bounding box per GPU placement workgroup. Three bytes per
    // pivot refine selection only in a block straddling the wind budget.
    pivots.resize(count);
    blocks.reserve((count + 63) / 64);
    for (uint first = 0; first < count; first += 64) {
        Vec3 lo(1e7f), hi(-1e7f);
        for (uint i = first; i < std::min(first + 64, count); ++i) {
            const auto& r = records[i];
            const Vec3 p{r[0].w, r[1].w, r[2].w};
            lo = glm::min(lo, p);
            hi = glm::max(hi, p);
        }
        blocks.push_back({(lo + hi) * .5f, (hi - lo) * .5f});
        const auto normalize = 255.f / glm::max(hi - lo, Vec3(1e-7f));
        for (uint i = first; i < std::min(first + 64, count); ++i) {
            const auto& r = records[i];
            const Vec3 v = glm::clamp((Vec3(r[0].w, r[1].w, r[2].w) - lo) * normalize + .5f, Vec3(0), Vec3(255));
            pivots[i] = {uint8_t(v.x), uint8_t(v.y), uint8_t(v.z)};
        }
    }
    buffer.append(d, records.data(), records.size_bytes());
    buffer.finish(d);
}
Scene::Scene(Device& d, Assets& a, Images& images) : d_(d), assets_(a), images_(images) {
}
const Model& Scene::model(const std::string& path) {
    if (auto it = models_.find(path); it != models_.end())
        return *it->second;
    auto next = images_.claimModel(path);
    if (!next)
        next = std::make_shared<Model>(assets_, images_, path);
    if (auto& p = next->page; p) {
        if (references_[p.get()]++ == 0)
            geometryBytes_ += p->capacity;
        else
            sharedGeometry_ += p->capacity;
    }
    return *models_.emplace(path, std::move(next)).first->second;
}
const Instances& Scene::instances(const std::string& path) {
    if (auto it = placements_.find(path); it != placements_.end())
        return *it->second;
    Placements asset;
    const auto data = asset.decode(assets_, path);
    auto next = std::make_shared<Instances>(d_, data);
    geometryBytes_ += next->buffer.capacity;
    return *placements_.emplace(path, std::move(next)).first->second;
}
void Scene::preload(const std::string& path) {
    const auto ext = assetExtension(path);
    if (ext == ".gltf" || ext == ".glb" || path.starts_with("@"))
        model(path);
    else if (ext == ".ibl")
        panorama(path);
    else if (ext == ".look")
        look(path);
    else if (ext == ".irradiance")
        field(path);
    else if (ext == ".instances")
        instances(path);
}
void Scene::prepare(const World& world) {
    environmentMaps(world);
    if (!world.environment.look.empty())
        look(world.environment.look);
    if (!world.environment.diffuseGI && !world.environment.irradiance.empty())
        field(world.environment.irradiance);
    for (const auto& [id, e] : world.entities()) {
        if (e.light && !e.light->cookie.empty())
            images_.get(e.light->cookie);
        for (const auto& [_, field] : e.particles3d)
            if (!field.texture.empty())
                images_.get(field.texture);
        if (e.decal)
            for (const auto* path : e.decal->textures())
                if (!path->empty())
                    images_.get(*path, true);
        if (!e.mesh)
            continue;
        const auto& m = *e.mesh;
        model(m.model).select(m.nodes, mask_, m.model);
        if (!m.lodModel.empty())
            model(m.lodModel).select(m.nodes, mask_, m.lodModel);
        if (!m.instances.empty())
            instances(m.instances);
        if (!m.texture.empty())
            images_.get(m.texture, true);
        for (auto& [name, s] : m.materials)
            for (const auto* path : s.textures())
                if (!path->empty())
                    images_.get(*path, true);
    }
}
std::vector<GpuAddress> Scene::trim(const Assets::Names& keep) {
    display.reset();
    std::vector<GpuAddress> dropped;
#ifdef IFSCAPE_DEV
    surfaces.clear();
    alpha_.clear();
#endif
    probes.clear();
    std::erase_if(fields_, [&](auto& row) {
        if (keep.contains(row.first))
            return false;
        d_.retire(row.second);
        return true;
    });
    std::erase_if(looks_, [&](auto& row) {
        if (keep.contains(row.first))
            return false;
        d_.retire(row.second);
        return true;
    });
    std::erase_if(maps_, [&](auto& row) {
        if (keep.contains(row.first))
            return false;
        d_.retire(row.second);
        return true;
    });
    paletteValues_.clear();
    poses_ = {};
    palettes_.clear();
    std::erase_if(models_, [&](auto& row) {
        if (!row.first.starts_with("assets/") || keep.contains(row.first))
            return false;
        if (const auto& p = row.second->page; p) {
            auto it = references_.find(p.get());
            if (--it->second == 0) {
                references_.erase(it);
                geometryBytes_ -= p->capacity;
                for (const auto& part : row.second->sections)
                    dropped.push_back((uint64_t(part.indexView.y) << 32) | part.indexView.x);
            } else
                sharedGeometry_ -= p->capacity;
        }
        d_.retire(row.second);
        return true;
    });
    std::erase_if(placements_, [&](auto& row) {
        if (keep.contains(row.first))
            return false;
        geometryBytes_ -= row.second->buffer.capacity;
        d_.retire(row.second);
        return true;
    });
    return dropped;
}
} // namespace ifscape::render::dx12
