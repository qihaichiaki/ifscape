#include "scene.hpp"
#include "sheen.hpp"
#include "rendering/ibl.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <glm/gtc/matrix_transform.hpp>
#include <algorithm>

namespace ifscape::render::dx12 {
uint Scene::sheenTable() {
    static_assert(sizeof(sheenLut) == 64 * 128 * 8);
    if (!sheen_) {
        auto table = std::make_shared<Texture>(d_);
        table->data = d_.texture(DXGI_FORMAT_R16G16B16A16_FLOAT, 64, 128, D3D12_RESOURCE_STATE_COPY_DEST);
        table->bytes = sizeof(sheenLut);
        d_.copyImage(table->data.Get(), 0, sheenLut, table->bytes);
        d_.barrier(table->data.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead);
        d_.gpu->CreateShaderResourceView(table->data.Get(), nullptr, table->view.cpu());
        sheen_ = std::move(table);
    }
    return sheen_->id();
}
const ProbeData& Scene::panorama(const std::string& file) {
    if (auto it = maps_.find(file); it != maps_.end())
        return it->second->data;
    const auto& bytes = assets_.bytes(file);
    const auto layout = readIbl(bytes, file);
    if (!dfg_) {
        auto table = std::make_shared<Texture>(d_);
        table->data = d_.texture(DXGI_FORMAT_R16G16_FLOAT, 64, 64, D3D12_RESOURCE_STATE_COPY_DEST);
        table->bytes = IblLayout::tableBytes;
        d_.copyImage(table->data.Get(), 0, bytes.data() + IblLayout::headerBytes, table->bytes);
        d_.barrier(table->data.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead);
        d_.gpu->CreateShaderResourceView(table->data.Get(), nullptr, table->view.cpu());
        dfg_ = std::move(table);
    }
    auto pano = std::make_shared<Panorama>(d_);
    pano->bytes = layout.bytes;
    pano->cube = d_.texture(hdrFormat, layout.edge, layout.edge, D3D12_RESOURCE_STATE_COPY_DEST,
                            D3D12_RESOURCE_FLAG_NONE, layout.levels, nullptr, 1, 6);
    auto offset = IblLayout::headerBytes + IblLayout::tableBytes;
    for (int level = 0; level < layout.levels; ++level) {
        const auto edge = layout.edge >> level;
        const size_t size = size_t(edge) * edge * 8;
        for (int face = 0; face < 6; ++face) {
            d_.copyImage(pano->cube.Get(), level + face * layout.levels, bytes.data() + offset, size);
            offset += size;
        }
    }
    d_.barrier(pano->cube.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead);
    D3D12_SHADER_RESOURCE_VIEW_DESC desc{};
    desc.Format = hdrFormat;
    desc.ViewDimension = D3D12_SRV_DIMENSION_TEXTURECUBE;
    desc.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
    desc.TextureCube.MipLevels = layout.levels;
    d_.gpu->CreateShaderResourceView(pano->cube.Get(), &desc, pano->view.cpu());
    auto& data = pano->data;
    data.local = Mat4(1);
    data.info = Vec4(1, layout.levels - 1, 0, 0);
    data.mapInfo = Vec4(pano->view.id(), 0, 0, 0);
    for (int i = 0; i < 9; ++i)
        data.sh[i] = Vec4(glm::make_vec3(layout.sh.data() + i * 3), 0);
    return maps_.emplace(file, std::move(pano)).first->second->data;
}
void Scene::environmentMaps(const World& world) {
    probes.clear();
    const auto& env = world.environment;
    if (!env.ibl.empty()) {
        auto sky = panorama(env.ibl);
        sky.local = glm::rotate(Mat4(1), -glm::radians(env.iblRotation), Vec3(0, 1, 0));
        sky.info.x = env.iblIntensity;
        sky.mapInfo.y = env.iblBackground;
        probes.push_back(sky);
    }
    const auto first = uint(probes.size());
    for (auto& [id, e] : world.entities()) {
        if (!e.visible || !e.probe)
            continue;
        const auto& volume = *e.probe;
        auto matrix = world.matrix(id);
        if (std::abs(glm::determinant(glm::mat3(matrix))) < 1e-10f)
            continue;
        auto room = panorama(volume.map);
        auto half = .5f * volume.size;
        for (int i = 0; i < 3; ++i) {
            const auto length = glm::length(Vec3(matrix[i]));
            half[i] *= length;
            matrix[i] /= length;
        }
        room.local = glm::inverse(matrix);
        room.halfFade = {half, volume.fade};
        room.info.x = volume.intensity;
        room.info.z = volume.projected ? 1.f : 0.f;
        room.info.w = float(volume.priority);
        probes.push_back(room);
    }
    std::stable_sort(probes.begin() + first, probes.end(),
                     [](const ProbeData& a, const ProbeData& b) { return a.info.w > b.info.w; });
    state.probes = {first, uint(probes.size()), dfg_ ? dfg_->id() : 0, 0};
}
} // namespace ifscape::render::dx12
