#include "terrain.hpp"
#include <stb_image.h>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
struct TerrainSurface3D {
    uint32_t slot{};
    Mat4 inverse{1};
    std::shared_ptr<const std::vector<std::string>> layers;
    std::vector<float> x, z;
    std::vector<uint8_t> pixels;
};

namespace {
void require(bool ok, const char* detail) {
    if (!ok)
        throw std::invalid_argument(std::string("terrain collider: ") + detail);
}
void checkAxis(std::vector<float>& axis, int size) {
    std::sort(axis.begin(), axis.end());
    axis.erase(std::unique(axis.begin(), axis.end()), axis.end());
    require(int(axis.size()) == size, "control grid and mesh dimensions disagree");
}
struct Cell {
    size_t index;
    float fraction;
};
Cell locate(const std::vector<float>& axis, float value) {
    const auto top = std::lower_bound(axis.begin() + 1, axis.end() - 1, value);
    const auto i = size_t(top - axis.begin() - 1);
    return {i, std::clamp((value - axis[i]) / (axis[i + 1] - axis[i]), 0.f, 1.f)};
}
} // namespace

void bindTerrain(CollisionMesh3D& mesh, const cgltf_material& source, uint32_t slot, const Mat4& node,
                 std::span<const float> positions) {
    const auto extras = Json::parse(source.extras.data);
    if (!extras.contains("ifscapeGround"))
        return;
    const auto& ground = extras.at("ifscapeGround");
    if (!ground.contains("layers"))
        return;
    require(!mesh.terrain, "use one tile per collision asset");
    const auto& names = ground.at("layers");
    require(names.is_array() && !names.empty() && names.size() <= 4 && ground.at("tiles").size() == names.size(),
            "expected 1..4 named surface layers");
    auto layers = std::make_shared<std::vector<std::string>>();
    for (const auto& name : names) {
        require(name.is_string(), "expected a layer name");
        const auto label = name.get<std::string>();
        require(!label.empty() && label.size() <= 256 && label.find('\0') == std::string::npos &&
                    std::find(layers->begin(), layers->end(), label) == layers->end(),
                "invalid or duplicate layer name");
        layers->push_back(label);
    }
    const auto* texture = source.occlusion_texture.texture;
    const auto* view = texture && texture->image ? texture->image->buffer_view : nullptr;
    require(view && view->size > 0 && view->size <= 1024 * 1024, "expected an embedded control map");
    const auto* data = cgltf_buffer_view_data(view);
    int w = 0, h = 0, channels = 0;
    require(data && stbi_info_from_memory(data, int(view->size), &w, &h, &channels) && w == h && w >= 9 && w <= 129 &&
                ((w - 1) & (w - 2)) == 0 && channels == 3,
            "invalid control map");
    using Pixels = std::unique_ptr<stbi_uc, decltype(&stbi_image_free)>;
    const Pixels image(stbi_load_from_memory(data, int(view->size), &w, &h, &channels, 3), stbi_image_free);
    require(bool(image), "unreadable control map");
    auto map = std::make_shared<TerrainSurface3D>();
    map->pixels.assign(image.get(), image.get() + size_t(w) * h * 3);
    map->slot = slot;
    map->layers = std::move(layers);
    require(std::abs(glm::determinant(node)) > 1.e-12f, "singular transform");
    map->inverse = glm::inverse(node);
    // Both LODs retain the complete perimeter. Recover the two exact axes
    // from it even on a coarsened or reordered heightfield.
    float left = positions[0], top = positions[2];
    for (size_t i = 0; i < positions.size(); i += 3) {
        left = std::min(left, positions[i]);
        top = std::min(top, positions[i + 2]);
    }
    for (size_t i = 0; i < positions.size(); i += 3) {
        if (positions[i + 2] == top)
            map->x.push_back(positions[i]);
        if (positions[i] == left)
            map->z.push_back(positions[i + 2]);
    }
    checkAxis(map->x, w);
    checkAxis(map->z, h);
    mesh.terrain = std::move(map);
}

SurfaceMix3D CollisionMesh3D::sample(size_t triangle, Vec3 localPoint) const {
    if (!terrain || triangle >= faces.size() || faces[triangle].material != terrain->slot)
        return {};
    const auto local = terrain->inverse * Vec4(localPoint, 1);
    if (!std::isfinite(local.x) || !std::isfinite(local.z))
        return {};
    const auto u = locate(terrain->x, local.x), v = locate(terrain->z, local.z);
    const auto width = terrain->x.size();
    const auto pixel = [&](size_t i) {
        const auto* rgb = &terrain->pixels[i * 3];
        return Vec3(rgb[0], rgb[1], rgb[2]) / 255.f;
    };
    const auto i = u.index + v.index * width;
    const auto overlay = glm::mix(glm::mix(pixel(i), pixel(i + 1), u.fraction),
                                  glm::mix(pixel(i + width), pixel(i + width + 1), u.fraction), v.fraction);
    Vec4 weights(0, overlay);
    float sum = 0;
    for (int k = 1; k < int(terrain->layers->size()); ++k)
        sum += weights[k];
    weights[0] = std::max(0.f, 1 - sum);
    return {terrain->layers, weights / std::max(1.f, sum)};
}
} // namespace ifscape
