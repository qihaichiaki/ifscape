#include "scene.hpp"
#include "physics/cloth/surface.hpp"
#include "rendering/frame_data.hpp"
#include "rendering/proximity.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <glm/ext/matrix_clip_space.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::render::dx12 {
namespace {
const Material3D& overrideFor(const Surface& mat, const Mesh& mesh) {
    auto it = mesh.materials.find(mat.name);
    if (it == mesh.materials.end())
        it = mesh.materials.find("*");
    return it == mesh.materials.end() ? mat.surface : it->second;
}
Vec4 linearTint(Vec4 c) {
    return Vec4(radiance(Vec3(c)), c.a);
}
float property(float surface, float instance, float source) {
    return surface >= 0 ? surface : instance >= 0 ? instance : source;
}
uint illustrationMode(std::string_view name) {
    const auto it = std::find(shadingNames.begin(), shadingNames.end(), name);
    if (it == shadingNames.end())
        throw std::invalid_argument("unknown shading model: " + std::string(name));
    return uint(it - shadingNames.begin());
}
} // namespace
void Scene::material(DrawData& out, const Mesh& mesh, const SurfaceMaps<Image>& mat) {
    const auto& slot = overrideFor(mat, mesh);
    const auto map = [&](const std::string& name, const Image& fallback) -> uint {
        if (!name.empty())
            return images_.get(name, true)->id();
        return fallback ? fallback->id() : 0;
    };
    const bool ground = mat.groundScale.x > 0;
    out.maps = {map(slot.albedo.empty() ? mesh.texture : slot.albedo, mat.base), map(slot.orm, mat.metalRough),
                map(slot.normal, mat.normal), map(slot.emissionMap, mat.glow)};
    out.flags.x = ground ? mat.occlusion->id() : map(slot.orm, mat.occlusion);
    out.flags.y = (mesh.doubleSided || mat.doubleSided ? TwoSided : 0) | (mesh.unlit || mat.unlit ? Unlit : 0) |
                  (mesh.castShadow ? CastShadow : 0) | (mesh.receiveShadow ? ReceiveShadow : 0) |
                  (ground ? Terrain : 0) | (mat.blend || mesh.color.a * slot.color.a < .999f ? Transparent : 0);
    out.flags.y |= uint(mesh.decalMask) << 16;
    out.factor = mat.factor * linearTint(slot.color);
    out.tint = linearTint(mesh.color);
    out.emission = Vec4(mat.emissive + slot.emission, mesh.emissive);
    out.pbr = {property(slot.metallic, mesh.metallic, mat.metallic),
               property(slot.roughness, mesh.roughness, mat.roughness),
               property(slot.normalScale, -1, slot.normal.empty() ? mat.normalScale : 1.f),
               property(slot.occlusion, -1, slot.orm.empty() ? mat.occlusionStrength : 1.f)};
    const auto uv = slot.uvOffset + Vec2(glm::fract(glm::dvec2(slot.scroll) * time_));
    out.mapping = ground ? Vec4(1, 1, 0, 0) : Vec4(slot.uvScale, uv);
    out.properties = {mat.cutoff, slot.pin ? -slot.sway : slot.sway, slot.transmission, slot.mirror};
    out.groundScale = mat.groundScale;
    out.groundExtent = mat.groundExtent;
    const auto coat = property(slot.clearcoat, -1, mat.clearcoat);
    const auto brush = property(slot.anisotropy, -1, mat.anisotropy);
    const auto fiber = slot.sheenColor.r < 0 ? mat.sheenColor : slot.sheenColor;
    const bool cloth = fiber != Vec3(0);
    const auto ior = property(slot.ior, -1, mat.ior);
    const auto refraction =
        (out.flags.y & (Transparent | Terrain)) || !ior ? 0.f : property(slot.refraction, -1, mat.refraction);
    out.finish = 0;
    const auto mode = illustrationMode(slot.shading);
    if (!(out.flags.y & Unlit) && (mode || coat > 0 || brush > 0 || ior != 1.5f || refraction > 0 || cloth)) {
        const auto spec = (ior - 1.f) / (ior + 1.f);
        const auto angle = double(slot.anisotropyRotation) + double(mat.anisotropyRotation);
        auto& f = finishes.emplace_back();
        f.coat = {
            coat, property(slot.clearcoatRoughness, -1, mat.clearcoatRoughness),
            property(slot.clearcoatNormalScale, -1, slot.clearcoatNormal.empty() ? mat.clearcoatNormalScale : 1.f),
            spec * spec};
        f.brush = {brush, float(std::cos(angle)), float(std::sin(angle)), ior};
        f.maps = {map(slot.clearcoatMap, mat.coatWeight), map(slot.clearcoatRoughnessMap, mat.coatRoughness),
                  map(slot.clearcoatNormal, mat.coatNormal), map(slot.anisotropyMap, mat.brush)};
        f.refraction = refraction;
        f.thickness = property(slot.thickness, -1, mat.thickness);
        f.refractionMap = refraction > 0 ? map(slot.refractionMap, mat.refractWeight) : 0;
        f.sheen = Vec4(fiber, property(slot.sheenRoughness, -1, mat.sheenRoughness));
        if (cloth) {
            state.probes.w = sheenTable();
            f.sheenMaps = {map(slot.sheenColorMap, mat.fiberColor), map(slot.sheenRoughnessMap, mat.fiberRoughness), 0,
                           0};
        }
        f.absorption = Vec4(slot.attenuationColor.r < 0 ? mat.attenuationColor : slot.attenuationColor,
                            property(slot.attenuationDistance, -1, mat.attenuationDistance));
        if (mode) {
            out.flags.y |= Illustrated;
            if (mode == Hair)
                out.flags.y |= FiberAxis;
            f.illustration = {mode, map(slot.shadeMap, {}), map(slot.matcapMap, {}), map(slot.shadeRamp, {})};
            f.shade = linearTint(slot.shadeColor);
            f.ink = linearTint(slot.inkColor);
            f.ramp = {slot.shadeThreshold, slot.shadeSoftness, slot.highlight, slot.rimLight};
            f.accents = {slot.inkWidth, slot.matcapStrength, slot.shadowStart, 0};
            if (!(out.flags.y & Transparent) && slot.inkWidth > 0)
                linework = true;
        }
        if (refraction > 0) {
            out.flags.y |= Transmissive;
            if (f.thickness > 0)
                out.flags.y |= VolumeBoundary | TwoSided;
        }
        out.finish = uint(finishes.size());
        (out.flags.y & Transparent ? layeredAlpha : layeredOpaque) = true;
    }
}
uint Scene::palette(const std::vector<Mat4>& entries) {
    auto [it, inserted] = palettes_.try_emplace(&entries, uint(bones.size()));
    if (inserted) {
        // Evaluations own stable storage until the next gather. Different
        // rigs can still produce exactly the same final bone transforms.
        const std::string_view bytes(reinterpret_cast<const char*>(entries.data()), entries.size() * sizeof(Mat4));
        auto [slot, unique] = paletteValues_.try_emplace(bytes, it->second);
        if (!unique)
            return it->second = slot->second;
        bones.insert(bones.end(), entries.begin(), entries.end());
        poses_.upload(entries.size() * sizeof(Mat4));
    }
    return it->second;
}
Box Scene::shape(DrawData& out, const MorphGeometry& data, const Pose& pose) {
    const auto weights = std::span(pose.morphs).subspan(data.first, data.targets.size());
    Box result;
    bool moving = false;
    for (size_t i = 0; i < weights.size(); ++i) {
        moving |= weights[i] != 0 && !data.targets[i].channels.empty();
        result.center += data.targets[i].offset.center * weights[i];
        result.half += data.targets[i].offset.half * std::abs(weights[i]);
    }
    if (moving) {
        for (int i = 0; i < 3; ++i) {
            if (!std::isfinite(std::abs(result.center[i]) + result.half[i]))
                throw std::runtime_error("morph weights exceed the position range");
            if (data.column[i] >= 0)
                out.morph[i] = uint(shapes.size() + data.column[i]);
        }
        out.morph.w = uint(data.stride);
        data.bake(weights, morph_);
        shapes.insert(shapes.end(), morph_.begin(), morph_.end());
    }
    return result;
}
#ifdef IFSCAPE_DEV
Json SurfaceInfo::maps(const Mesh* mesh) const {
    Json result = Json::object();
    const auto& slot = mesh ? overrideFor(part->material, *mesh) : part->material.surface;
    if (!slot.sourceFile.empty())
        result["source"] = slot.sourceFile;
    const auto use = [&](size_t index, const char* key, const std::string& alternate) {
        const auto& source = alternate.empty() ? part->sources[index] : alternate;
        if (!source.empty())
            result[key] = source;
    };
    use(0, "albedo", slot.albedo.empty() && mesh ? mesh->texture : slot.albedo);
    use(1, "metalRough", slot.orm);
    use(2, "normal", slot.normal);
    const bool ground = part->material.groundScale.x > 0;
    use(3, ground ? "layerWeights" : "occlusion", ground ? std::string{} : slot.orm);
    use(4, "emission", slot.emissionMap);
    use(5, "clearcoat", slot.clearcoatMap);
    use(6, "clearcoatRoughness", slot.clearcoatRoughnessMap);
    use(7, "clearcoatNormal", slot.clearcoatNormal);
    use(8, "anisotropy", slot.anisotropyMap);
    use(9, "refraction", slot.refractionMap);
    use(10, "sheenColor", slot.sheenColorMap);
    use(11, "sheenRoughness", slot.sheenRoughnessMap);
    if (!slot.shadeMap.empty())
        result["shadeMap"] = slot.shadeMap;
    if (!slot.shadeRamp.empty())
        result["shadeRamp"] = slot.shadeRamp;
    if (!slot.matcapMap.empty())
        result["matcapMap"] = slot.matcapMap;
    return result;
}
#endif
void Scene::add(const Mesh& mesh, const Mat4& matrix, bool distant, float weight, float terrainWeight) {
    const auto& file = distant ? mesh.lodModel : mesh.model;
    const auto& src = model(file);
    src.select(mesh.nodes, mask_, file);
    const bool animated = !mesh.animation.empty() || !mesh.blendAnimation.empty() || !mesh.layers.empty() ||
                          !mesh.constraints.empty() || !mesh.morphs.empty() || mesh.springs || mesh.inertia;
    const auto* stream = mesh.instances.empty() ? nullptr : &instances(mesh.instances);
    if (stream && (animated || !mesh.occluders.empty()))
        throw std::invalid_argument(mesh.instances + ": placements require a rigid mesh without occluder capsules");
    const bool sample = animated && !(distant && src.clips().empty());
    const Pose& fixed = sample ? poses_.get(src, mesh, distant) : src.bindPose;
    const Pose& pose = sample && !mesh.deformation ? display.pose(owner_, distant, src, fixed) : fixed;
    const auto nearFade = proximityFade(mesh, matrix, Vec3(state.eyeTime), src, pose, file);
    for (const auto& section : src.sections) {
        if ((!mask_.empty() && !mask_[section.node]) || !overrideFor(section.material, mesh).visible)
            continue;
        DrawData item{};
        material(item, mesh, section.material);
        const bool alpha = item.flags.y & Transparent;
        if (stream && (alpha || section.skin >= 0 || section.morph))
            throw std::invalid_argument(mesh.instances + ": placements require rigid OPAQUE or MASK geometry");
        const bool skinned = section.skin >= 0;
        const auto& node = pose.matrices[section.node];
        item.object = stream || skinned ? matrix : matrix * node;
        item.node = stream ? node : Mat4(1);
        if (glm::determinant(glm::mat3(item.object)) * (stream ? glm::determinant(glm::mat3(node)) : 1.f) < 0)
            item.flags.y |= Flipped;
        item.geometry = section.geometry;
        item.indexView = section.indexView;
        if (clusterPixels > 0 && section.clusterCount && !stream && !skinned && !alpha && !section.morph &&
            !mesh.deformation && !item.properties.y && !(item.flags.y & (Transmissive | Terrain))) {
            if (section.clusterCount > 16777216u - clusterCount)
                throw std::runtime_error("D3D12 cluster candidate limit exceeded (16777216)");
            // An upper bound on the largest singular value. For a rigid
            // node with non-uniform scale this is the longest axis, and
            // a shear from a chain of transforms stays conservative.
            const glm::mat3 basis(item.object);
            const auto gram = glm::transpose(basis) * basis;
            const auto sums = glm::abs(gram[0]) + glm::abs(gram[1]) + glm::abs(gram[2]);
            const float stretch = std::sqrt(std::max({sums.x, sums.y, sums.z}));
            item.flags.y |= Clustered;
            item.indexView.z = section.clusterStart + section.clusterBytes - item.geometry.z;
            for (uint first = 0; first < section.clusterCount; first += 64)
                clusterJobs.push_back({uint(draws.size()), section.clusterStart, first, stretch});
            clusterCount += section.clusterCount;
            clusterCommands += section.clusterCommands;
        }
        item.detail = {nearFade, weight, terrainWeight, section.material.groundHeightBlend};
        if (mesh.cutaway && state.cutaway.w > 0)
            item.flags.y |= Cutaway;
        item.morph = uint4(NoOffset, NoOffset, NoOffset, 0);
        item.trace = uint4(0, 0, NoOffset, NoOffset);
        const Box shift = section.morph ? shape(item, *section.morph, pose) : Box{};
        const auto* skin = skinned ? &pose.palettes[section.skin] : nullptr;
        item.flags.z = skin ? palette(*skin) : NoOffset;
        item.flags.w = stream ? stream->buffer.view.id() : 0;
        Box box = skin ? section.posedBox(*skin, &shift) : section.box.expandedBy(shift);
        if (mesh.deformation && mesh.cloth) {
            const auto& part = mesh.deformation->parts.at(&section - src.sections.data());
            if (part.data.size() != size_t(section.vertexCount) * 10)
                throw std::runtime_error(file + ": cloth topology mismatch");
            const auto base = uint(shapes.size());
            item.morph = uint4(base, base + 3, base + 6, 10);
            item.properties.y = 0;
            shapes.insert(shapes.end(), part.data.begin(), part.data.end());
            box = part.box;
        }
        item.center = box.center;
        const float gust = std::abs(item.properties.y) * glm::length(Vec2(state.fogWind.z, state.fogWind.w)) *
                               (1.4f + state.breeze.x * 2.8f) +
                           (stream && item.properties.y != 0 && state.breeze.z > 0 ? 1.f : 0.f);
        item.halfBox = Vec4(box.half, gust);
        item.range = uint4(stream ? stream->count : 1, slots, section.vertexCount, 0);
        item.distances = Vec4(0);
        if (stream) {
            item.range.w = uint(jobs.size());
            if (item.properties.y != 0 && (state.fogWind.z != 0 || state.fogWind.w != 0 || state.breeze.z > 0))
                wind.push_back({uint(draws.size()), stream});
            if (stream->count > 16777216u - slots)
                throw std::runtime_error("D3D12 too many visible-placement candidates (limit 16777216)");
            const float start = distant ? mesh.lodDistance : 0;
            const float end = !distant && !mesh.lodModel.empty() ? mesh.lodDistance : mesh.cullDistance;
            item.distances = {start, end, std::min(start, mesh.fadeDistance),
                              std::min(std::max(0.f, end - start), mesh.fadeDistance)};
            for (uint first = 0; first < stream->count; first += 64)
                jobs.push_back({uint(draws.size()), first});
            slots += stream->count;
        }
        triangles_ += uint64_t(section.count / 3) * item.range.x;
#ifdef IFSCAPE_DEV
        const SurfaceInfo surface{src.file, section.material.name, section.nodeSelector, uint(section.node), &section};
#endif
        if (alpha) {
            const auto distance = glm::length(Vec3(state.eyeTime) - Vec3(item.object * Vec4(item.center, 1)));
            alpha_.push_back({item, distance, owner_});
#ifdef IFSCAPE_DEV
            alpha_.back().surface = surface;
#endif
        } else {
            draws.push_back(item);
            owners.push_back(owner_);
#ifdef IFSCAPE_DEV
            surfaces.push_back(surface);
#endif
        }
    }
}
const Scene::Look& Scene::look(const std::string& name) {
    if (auto it = looks_.find(name); it != looks_.end())
        return *it->second;
    auto next = std::make_shared<Look>(d_);
    const auto pixels = next->read(assets_, name);
    const auto side = next->side;
    next->volume =
        d_.texture(hdrFormat, side, side, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_FLAG_NONE, 1, nullptr, side);
    d_.copyImage(next->volume.Get(), 0, pixels.data(), pixels.size());
    d_.barrier(next->volume.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead);
    d_.gpu->CreateShaderResourceView(next->volume.Get(), nullptr, next->view.cpu());
    return *looks_.emplace(name, std::move(next)).first->second;
}
Scene::Field::Field(Device& d, const FieldGrid& shape, std::span<const uint8_t> bytes)
    : grid(shape), data(d, bytes.size()) {
    data.append(d, bytes.data(), bytes.size());
    data.finish(d);
}
const Scene::Field& Scene::field(const std::string& name) {
    if (auto it = fields_.find(name); it != fields_.end())
        return *it->second;
    FieldGrid grid;
    const auto bytes = grid.read(assets_, name);
    auto next = std::make_shared<Field>(d_, grid, bytes);
    return *fields_.emplace(name, std::move(next)).first->second;
}
Json Scene::fieldStats() const {
    size_t bytes = 0;
    for (const auto& [name, map] : fields_)
        bytes += map->data.used;
    const bool active = state.fieldMix.x > 0;
    Json result = {{"supported", true},
                   {"requested", !currentField_.empty()},
                   {"enabled", active},
                   {"gpuBytes", bytes},
                   {"volumes", fields_.size()}};
    if (active) {
        const auto& n = state.fieldSize;
        result["grid"] = {n.x, n.y, n.z};
        result["samples"] = n.x * n.y * n.z;
        result["spacing"] = {state.fieldSpacing.x, state.fieldSpacing.y, state.fieldSpacing.z};
        result["origin"] = {state.fieldOrigin.x, state.fieldOrigin.y, state.fieldOrigin.z};
    }
    return result;
}
void Scene::environment(const Context& c, Viewport viewport) {
    const auto& env = c.world.environment;
    const auto& camera = display.camera;
    const auto aspect = float(c.width) / c.height;
    const auto h = camera.height * .5f;
    // Explicit zero-to-one reversed Z. Never change GLM's global conventions:
    // gameplay projects through the same camera on every host.
    const auto projection =
        camera.ortho ? glm::orthoRH_ZO(-h * aspect, h * aspect, -h, h, camera.farPlane, camera.nearPlane)
                     : glm::perspectiveRH_ZO(glm::radians(camera.fov), aspect, camera.farPlane, camera.nearPlane);
    state.vp = projection * glm::lookAt(camera.eye, camera.target, camera.up);
    state.inverseVP = glm::inverse(state.vp);
    const auto rows = glm::transpose(state.vp);
    state.planes[0] = rows[3] + rows[0];
    state.planes[1] = rows[3] - rows[0];
    state.planes[2] = rows[3] + rows[1];
    state.planes[3] = rows[3] - rows[1];
    state.planes[4] = rows[2];
    state.planes[5] = rows[3] - rows[2];
    for (auto& plane : state.planes)
        plane /= glm::length(Vec3(plane));
    state.eyeTime = Vec4(camera.eye, float(display.time));
    const auto window = sightline(camera);
    state.cutaway = window.axis;
    state.cutawaySize = window.size;
    state.sunDir = Vec4(glm::normalize(env.direction), env.sunSize);
    state.sunLight = Vec4(radiance(env.sun) * env.intensity, env.shadows ? 1.f : 0.f);
    state.photons = uint4(0);
    state.focusRegion = Vec4(0);
    state.sky = Vec4(radiance(env.sky), env.haze);
    state.horizon = Vec4(radiance(env.horizon), env.bloomThreshold);
    state.ground = Vec4(radiance(env.ground), camera.ortho ? 1.f : 0.f);
    state.ambient = Vec4(radiance(env.ambient), env.filmic ? 1.f : 0.f);
    state.fogWind = {env.fogStart, env.fogEnd, env.wind.x, env.wind.y};
    std::array<Vec4, FoliageTrail::capacity * 2> contacts{};
    const auto count = c.world.foliage.sample(c.worldTime, contacts);
    state.breeze = {env.windGust, 0, float(count), 0};
    Vec2 lo(0), hi(0);
    for (size_t i = 0; i < count; ++i) {
        const auto& q = contacts[i * 2];
        const Vec2 root(q.x, q.z);
        lo = i ? glm::min(lo, root - q.w) : root - q.w;
        hi = i ? glm::max(hi, root + q.w) : root + q.w;
    }
    state.brushExtent = Vec4(lo, hi);
    std::copy(contacts.begin(), contacts.end(), state.brushes);
    state.grade = {std::exp2(env.exposure), env.bloom, env.vignette, env.saturation};
    state.balance = colorBalance(env);
    currentField_ = env.irradiance;
    state.fieldMix = Vec4(0);
    if (!env.diffuseGI && !currentField_.empty() && env.irradianceBlend > 0) {
        const auto& map = field(currentField_);
        const auto& grid = map.grid;
        state.fieldOrigin = Vec4(grid.origin, env.irradianceBias);
        state.fieldSpacing = Vec4(grid.spacing, 1.f / grid.range());
        state.fieldSize = uint4(grid.counts[0], grid.counts[1], grid.counts[2], map.data.view.id());
        state.fieldMix = Vec4(env.irradianceBlend, env.irradianceIntensity, 0, 0);
    }
    currentLook_ = env.look;
    state.lookLow = state.lookScale = Vec4(0);
    if (!currentLook_.empty() && env.lookStrength > 0) {
        const auto& table = look(currentLook_);
        state.lookLow = Vec4(table.low, table.linear ? -env.lookStrength : env.lookStrength);
        state.lookScale = Vec4(Vec3(1) / (table.high - table.low), float(table.view.id()));
    }
    state.screen = {viewport.width, viewport.height, 1.f / viewport.width, 1.f / viewport.height};
    state.display = {viewport.width, viewport.height, 1, 1};
    state.mist = {env.mistDensity, env.mistHeight, 1.f / env.mistHalfHeight, env.mistSun};
    state.mistTint = Vec4(radiance(env.mistColor), env.ambientOcclusion);
    state.clouds = {env.clouds, env.cloudScale, env.cloudSpeed, env.stars};
    state.cloudInk = Vec4(radiance(env.cloudShade), env.cloudBands);
    state.night = {env.moon, env.nebula, env.aurora, env.shafts};
    state.traceSettings = {env.shadowSoftness, camera.farPlane, env.occlusionRadius, 0};
    state.reflection = {env.reflections, env.reflectionDistance, env.reflectionRoughness, env.rampPhase};
    state.reflected = uint4(0);
    state.transmitted = uint4(0);
    state.raster = {viewport.x, viewport.y, 0, 0};
    state.previousWind = Vec4(0);
    state.lens = {camera.nearPlane, camera.farPlane, 0, float(c.frame % 4096)};
    environmentMaps(c.world);
    for (const auto& [id, e] : c.world.entities()) {
        if (!e.light || !e.visible || e.light->range <= 0 || e.light->intensity <= 0)
            continue;
        const auto& lamp = *e.light;
        const float cone = glm::radians(lamp.cone);
        Vec3 center = e.position, axis(0, 0, -1), up(0, 1, 0);
        if (cone > 0 || !e.parent.empty()) {
            const auto world = e.parent.empty() ? e.matrix() : c.world.matrix(id);
            center = Vec3(world[3]);
            const auto z = -Vec3(world[2]);
            if (glm::length(z) > 1e-6f)
                axis = glm::normalize(z);
            up = Vec3(world[1]);
        }
        lights.push_back({Vec4(center, lamp.range),
                          Vec4(radiance(lamp.color) * lamp.intensity, cone > 0 ? std::cos(cone) : -2.f),
                          Vec4(axis, std::cos(cone * (1 - lamp.softness))),
                          Vec4(lamp.shadows ? 1.f : 0.f, lamp.scatter, lamp.priority, 0), Vec4(0), Vec4(0)});
        if (lamp.scatter > 0)
            state.traceSettings.w += 1;
        if ((!lamp.cookie.empty() || lamp.scatter > 0) && lamp.cone > 0) {
            auto& light = lights.back();
            if (glm::length(glm::cross(axis, up)) < 1e-6f)
                up = std::abs(axis.y) > .95f ? Vec3(0, 0, 1) : Vec3(0, 1, 0);
            const Vec3 right = glm::normalize(glm::cross(axis, up));
            const float scale = .5f / std::tan(cone);
            light.cookieU = Vec4(right * scale, 0);
            light.cookieV = Vec4(glm::cross(axis, right) * scale, 0);
            if (!lamp.cookie.empty())
                light.volume.w = float(images_.get(lamp.cookie)->id());
        }
        lights.back().cookieU.w =
            lamp.sourceRadius > 0 ? lamp.sourceRadius : env.shadowSoftness * std::min(.1f, .02f * lamp.range);
    }
}
void Scene::gather(const Context& c, Viewport viewport, bool adaptive, float fraction) {
    display.begin(c, fraction);
    time_ = display.time;
    draws.clear();
    finishes.clear();
    decals.begin();
    particleFields = false;
    layeredAlpha = layeredOpaque = linework = false;
    owners.clear();
#ifdef IFSCAPE_DEV
    surfaces.clear();
#endif
    bones.clear();
    shapes.clear();
    lights.clear();
    jobs.clear();
    clusterJobs.clear();
    clusterCount = clusterCommands = 0;
    clusterPixels = adaptive ? c.world.environment.clusterPixels : 0.f;
    wind.clear();
    alpha_.clear();
    paletteValues_.clear();
    poses_.clear();
    palettes_.clear();
    slots = opaque = 0;
    triangles_ = fragments_ = reduced_ = 0;
    environment(c, viewport);
    for (const auto& [id, e] : c.world.entities()) {
        if (!e.visible)
            continue;
        if (!e.particles3d.empty())
            particleFields = true;
        const bool visibleMesh = e.mesh && e.mesh->color.a > 0;
        if (!visibleMesh && !e.decal)
            continue;
        const auto matrix = display.object(e.instance, e.parent.empty() ? e.matrix() : c.world.matrix(id));
        if (e.decal)
            decals.add(images_, *e.decal, matrix, id);
        if (!visibleMesh)
            continue;
        const auto& m = *e.mesh;
        owner_ = e.instance;
        if (std::abs(glm::determinant(glm::mat3(matrix))) < 1e-10f)
            continue;
        if (!m.instances.empty()) {
            add(m, matrix, false, 1);
            if (!m.lodModel.empty())
                add(m, matrix, true, 1);
            continue;
        }
        const float distance = glm::distance(display.camera.eye, Vec3(matrix[3]));
        if (m.cullDistance > 0 && distance >= m.cullDistance)
            continue;
        const auto fade = [&](float a, float b) {
            return m.fadeDistance <= 0 || b <= a ? 1.f
                                                 : std::min(1.f, (b - distance) / std::min(b - a, m.fadeDistance));
        };
        const bool distant = !m.lodModel.empty() && distance >= m.lodDistance;
        reduced_ += distant;
        if (!distant && !m.lodModel.empty()) {
            const float keep = fade(0, m.lodDistance);
            const auto& parts = model(m.model).sections;
            if (keep < 1 && parts.size() == 1 && parts.front().terrainTarget)
                add(m, matrix, false, 1, 1 - keep);
            else {
                add(m, matrix, false, keep);
                if (keep < 1)
                    add(m, matrix, true, -keep);
            }
        } else
            add(m, matrix, distant, fade(m.lodDistance, m.cullDistance));
    }
    owner_ = 0;
    for (const auto& p : c.particles) {
        if (!p.in3D || p.model.empty() || p.life <= 0)
            continue;
        const float lag = display.rewind(p);
        const float t = std::clamp((p.age - lag) / p.life, 0.f, 1.f);
        const auto size = p.aspect * glm::mix(p.size, p.endSize, t);
        const auto color = glm::mix(p.color, p.endColor, t);
        if (color.a <= 0 || glm::any(glm::lessThanEqual(size, Vec3(.0001f))))
            continue;
        Mesh m;
        m.model = p.model;
        m.color = Vec4(Vec3(color), 1);
        m.emissive = p.glow;
        m.castShadow = false;
        add(m, Transform{p.position - lag * p.velocity, p.angles - lag * p.angularVelocity, size}.matrix(), false, color.a);
        ++fragments_;
    }
    opaque = uint(draws.size());
    if (layeredOpaque)
        state.transmitted.w =
            uint(std::count_if(draws.begin(), draws.end(), [](const DrawData& d) { return d.flags.y & Transmissive; }));
    std::stable_sort(alpha_.begin(), alpha_.end(),
                     [](const Alpha& a, const Alpha& b) { return a.distance > b.distance; });
    for (auto& entry : alpha_) {
        draws.push_back(entry.data);
        owners.push_back(entry.owner);
#ifdef IFSCAPE_DEV
        surfaces.push_back(entry.surface);
#endif
    }
    state.counts = {uint(draws.size()), uint(jobs.size()), uint(lights.size()), opaque};
    state.decals = decals.upload(d_);
    // Graphics, ray hits and transport all see one table. Ordinary meshes
    // keep the same indirect draw stride and upload no extra records.
    const auto layers = d_.put(finishes);
    d_.cmd->SetGraphicsRootShaderResourceView(14, layers);
    d_.cmd->SetComputeRootShaderResourceView(14, layers);
}
Json Scene::stats() const {
    Json result = {{"modelCount", models_.size()},
                   {"layeredDraws", finishes.size()},
                   {"illustratedDraws", std::count_if(draws.begin(), draws.end(),
                                                      [](const DrawData& d) { return d.flags.y & Illustrated; })},
                   {"ink", linework},
                   {"decals", decals.stats()},
                   {"transmissiveDraws", state.transmitted.w},
                   {"placementStreams", placements_.size()},
                   {"geometryBytes", geometryBytes_},
                   {"geometryPages", references_.size()},
                   {"geometryBytesSaved", sharedGeometry_},
                   {"drawCandidates", draws.size()},
                   {"placementCandidates", slots},
                   {"triangleCandidates", triangles_},
                   {"clusterCandidates", clusterCount},
                   {"clusterCapacity", clusterCommands},
                   {"clusterPixels", clusterPixels},
                   {"lights", lights.size()},
                   {"fragments", fragments_},
                   {"reducedDetails", reduced_},
                   {"reverseZ", true},
                   {"samples", 1},
                   {"morphUploadBytes", shapes.size() * 4}};
    poses_.describe(result);
    if (display.active()) {
        result["displayDelayTicks"] = display.delay;
        const auto& v = display.camera;
        result["displayCamera"] = {
            {"eye", {v.eye.x, v.eye.y, v.eye.z}}, {"target", {v.target.x, v.target.y, v.target.z}}, {"fov", v.fov}};
    }
    size_t probeBytes = dfg_ ? dfg_->bytes : 0;
    if (sheen_)
        probeBytes += sheen_->bytes;
    for (auto& [name, map] : maps_)
        probeBytes += map->bytes;
    result["probeBytes"] = probeBytes;
    result["probes"] = maps_.size();
    result["probeVolumes"] = state.probes.y - state.probes.x;
    result["irradiance"] = fieldStats();
    result["scatteringLights"] = uint(state.traceSettings.w);
    size_t bytes = 0;
    for (const auto& [name, lut] : looks_)
        bytes += lut->bytes();
    Json color = {{"bytes", bytes}, {"volumes", looks_.size()}, {"filmic", state.ambient.w > 0}};
    if (auto it = looks_.find(currentLook_); it != looks_.end()) {
        color["look"] = it->first;
        color["space"] = it->second->linear ? "linear" : "srgb";
        color["edge"] = it->second->side;
    }
    result["color"] = std::move(color);
    return result;
}
} // namespace ifscape::render::dx12
