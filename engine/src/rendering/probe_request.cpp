#include "probe_request.hpp"
#include "cube.hpp"
#include <algorithm>
#include <cmath>
#include <cstring>
#include <stdexcept>

namespace ifscape::render {
ProbeRequest::ProbeRequest(const Context& source, const Json& settings) : c(source.audio) {
    const int n = settings.at("size").get<int>();
    if (n < 16 || n > 1024 || (n & (n - 1)))
        throw std::invalid_argument("unsupported HDR capture resolution");

    // Isolate the temporary cameras and exclusions. Never advance gameplay,
    // run a draw script or include an existing room probe in its own source.
    c.frame = source.frame;
    c.time = source.time;
    c.worldTime = source.worldTime;
    c.width = n;
    c.height = n;
    c.world = source.world;
    auto& camera = c.world.camera3d;
    if (settings.contains("anchor")) {
        const auto frame = c.world.matrix(settings.at("anchor").get<std::string>());
        camera.eye = Vec3(frame[3]);
        for (int i = 0; i < 3; ++i)
            basis[i] = glm::normalize(Vec3(frame[i]));
        if (!(glm::determinant(basis) > .9999f))
            throw std::invalid_argument("probe anchor needs a non-mirrored, unsheared frame");
    } else {
        const auto p = settings.at("at").get<std::array<float, 3>>();
        camera.eye = {p[0], p[1], p[2]};
    }
    if (!std::isfinite(glm::length(camera.eye)))
        throw std::invalid_argument("invalid capture point");
    camera.ortho = false;
    camera.fov = 90.f;
    camera.nearPlane = std::min(camera.nearPlane, .04f);
    for (const auto& [id, e] : c.world.entities())
        if (e.probe)
            c.world.get(id).probe.reset();
    for (const auto& id : settings.at("exclude"))
        source.world.get(id.get<std::string>());
    for (const auto& id : settings.at("exclude"))
        c.world.destroy(id.get<std::string>());
    c.world.environment.bloom = 0;
    c.world.environment.samples = 1; // toolchain downsamples the supersampled faces

    camera.up = basis * cubeUp[0];
    camera.target = camera.eye + basis * cubeAxes[0];
    if (!settings.contains("grid"))
        return;
    camera.up = Vec3(0, 1, 0);
    if (settings.contains("anchor") || n > 64)
        throw std::invalid_argument("use an axis-aligned irradiance grid and 16..64 face pixels");
    bounces = settings.at("bounces").get<int>();
    exposure = settings.at("exposure").get<float>();
    if (bounces < 1 || bounces > 4 || !(std::abs(exposure) <= 24))
        throw std::invalid_argument("expected 1..4 irradiance bounces and exposure within +/-24");
    grid.counts = settings.at("grid").get<std::array<uint32_t, 3>>();
    const auto step = settings.at("spacing").get<std::array<float, 3>>();
    grid.spacing = Vec3(step[0], step[1], step[2]);
    grid.origin = camera.eye;
    const auto count = grid.validate();
    const auto center = (grid.origin + grid.point(count - 1)) * .5f;
    camera.eye = center + Vec3(0, 0, 1);
    camera.target = center;
    camera.aperture = 0;
    camera.nearPlane = .005f;
    camera.farPlane = std::max(camera.farPlane, grid.range() * 1.1f);
    auto& env = c.world.environment;
    c.world.ocean.reset();
    env.irradiance.clear();
    env.irradianceIntensity = env.irradianceBlend = 1.f;
    env.mirrorScale = env.mistDensity = 0;
    env.shadowSize = std::max(env.shadowSize, glm::length(grid.point(count - 1) - grid.origin) + 2 * grid.range());
    env.shadowCascades = 1;
    for (const auto& [id, entity] : c.world.entities())
        if (entity.mesh) {
            auto& mesh = *c.world.get(id).mesh;
            mesh.lodModel.clear();
            mesh.lodDistance = mesh.cullDistance = mesh.nearFade = 0;
        }
}
Bytes ProbeRequest::encode(std::span<FieldSample> points, Json& report) const {
    const size_t count = points.size();
    if (count != grid.validate())
        throw std::runtime_error("incomplete irradiance grid");
    float peak = 0;
    for (auto& point : points) {
        for (auto& coeff : point.sh) {
            coeff = Vec4(Vec3(coeff) * std::exp2(exposure), coeff.w);
            if (!glm::all(glm::lessThanEqual(glm::abs(coeff), Vec4(65504))))
                throw std::runtime_error("irradiance out of range; reduce baking exposure");
        }
        const auto& mean = point.sh[0];
        peak = std::max({peak, mean.x, mean.y, mean.z});
    }
    Bytes out(sizeof(FieldGrid) + points.size_bytes());
    std::memcpy(out.data(), &grid, sizeof(FieldGrid));
    std::memcpy(out.data() + sizeof(FieldGrid), points.data(), points.size_bytes());
    const auto ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
    report = {{"size", c.width},    {"frame", c.frame}, {"scene", c.world.name}, {"grid", grid.counts},
              {"bounces", bounces}, {"samples", count}, {"maxMean", peak},       {"elapsedMs", ms}};
    return out;
}
} // namespace ifscape::render
