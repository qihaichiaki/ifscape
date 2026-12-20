#include "stage.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>
#include <stdexcept>

namespace ifscape::render {
namespace {
constexpr Vec3 axes[] = {{1, 0, 0}, {-1, 0, 0}, {0, 1, 0}, {0, -1, 0}, {0, 0, 1}, {0, 0, -1}};
constexpr Vec3 up[] = {{0, -1, 0}, {0, -1, 0}, {0, 0, 1}, {0, 0, -1}, {0, -1, 0}, {0, -1, 0}};

Vec3 octDirection(int x, int y) {
    Vec3 v((x + .5f) / 8.f - 1.f, (y + .5f) / 8.f - 1.f, 0);
    v.z = 1 - std::abs(v.x) - std::abs(v.y);
    if (v.z < 0) {
        const auto a = v;
        v.x = std::copysign(1 - std::abs(a.y), a.x);
        v.y = std::copysign(1 - std::abs(a.x), a.y);
    }
    return glm::normalize(v);
}

struct Projector {
    struct Ray {
        Vec3 direction;
        double area{};
        std::array<float, 9> basis;
    };
    struct Tap {
        int pixel;
        float weight;
    };
    std::vector<Ray> rays;
    std::array<std::vector<Tap>, 256> kernels;

    explicit Projector(int size) {
        // Project the six GL faces directly onto the real SH basis. Fold
        // both the Lambert cosine convolution and 1/pi into the transfer.
        double solid = 0.;
        rays.reserve(6 * size * size);
        for (int face = 0; face < 6; ++face) {
            const auto right = glm::cross(axes[face], up[face]);
            for (int j = 0; j < size; ++j)
                for (int i = 0; i < size; ++i) {
                    const float u = (i + .5f) * 2 / size - 1, v = (j + .5f) * 2 / size - 1;
                    const auto dir = glm::normalize(axes[face] + right * u + up[face] * v);
                    const float x = dir.x, y = dir.y, z = dir.z;
                    const double area = std::pow(1. + u * u + v * v, -1.5);
                    solid += area;
                    rays.push_back({dir,
                                    area,
                                    {1, 2 * y, 2 * z, 2 * x, 3.75f * x * y, 3.75f * y * z, (5.f / 16) * (3 * z * z - 1),
                                     3.75f * z * x, (15.f / 16) * (x * x - y * y)}});
                }
        }
        for (auto& ray : rays)
            for (auto& value : ray.basis)
                value *= float(ray.area / solid);
        // Visibility needs a narrow lobe around each ray, not a diffuse
        // cosine integral. Normalize the kernel including across cube seams.
        for (int i = 0; i < 256; ++i) {
            const auto normal = octDirection(i % 16, i / 16);
            double total = 0;
            for (size_t index = 0; index < rays.size(); ++index) {
                const auto& ray = rays[index];
                const auto cosine = glm::dot(normal, ray.direction);
                if (cosine <= .9f)
                    continue;
                const auto w = std::pow(double(cosine), 104.) * ray.area;
                kernels[i].push_back({int(index), float(w)});
                total += w;
            }
            for (auto& tap : kernels[i])
                tap.weight /= float(total);
        }
    }
    void integrate(FieldSample& point, std::span<const Vec4> pixels, bool first) const {
        std::array<glm::dvec3, 9> sh{};
        for (size_t i = 0; i < pixels.size(); ++i) {
            const auto color = glm::dvec3(pixels[i]);
            if (!std::isfinite(color.x + color.y + color.z + pixels[i].w))
                throw std::runtime_error("nonfinite radiance in capture");
            for (size_t j = 0; j < 9; ++j)
                sh[j] += color * double(rays[i].basis[j]);
        }
        for (size_t j = 0; j < 9; ++j)
            point.sh[j] = Vec4(Vec3(sh[j]), 0);
        if (!first)
            return;
        const auto pack = [](float value) { return uint32_t(std::round(65535 * std::clamp(value, 0.f, 1.f))); };
        for (size_t k = 0; k < kernels.size(); ++k) {
            float mean = 0, square = 0;
            for (const auto& tap : kernels[k]) {
                const float distance = pixels[tap.pixel].w;
                mean += tap.weight * distance;
                square += tap.weight * distance * distance;
            }
            point.visibility[k] = pack(mean) | (pack(square) << 16u);
        }
    }
};
} // namespace

Bytes Stage::bakeField(Context& c, const Json& settings, Json& report) {
    const auto start = std::chrono::steady_clock::now();
    if (!IrradianceField::supported())
        throw std::runtime_error("irradiance baking requires native GL 4.3");
    const auto n = c.width;
    if (settings.contains("anchor") || n > 64)
        throw std::invalid_argument("use an axis-aligned irradiance grid and 16..64 face pixels");
    const int bounces = settings.at("bounces").get<int>();
    const float exposure = settings.at("exposure").get<float>();
    if (bounces < 1 || bounces > 4 || !(std::abs(exposure) <= 24))
        throw std::invalid_argument("expected 1..4 irradiance bounces and exposure within +/-24");
    FieldGrid grid;
    grid.counts = settings.at("grid").get<std::array<uint32_t, 3>>();
    const auto step = settings.at("spacing").get<std::array<float, 3>>();
    grid.spacing = Vec3(step[0], step[1], step[2]);
    auto& camera = c.world.camera3d;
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
    for (const auto& [id, source] : c.world.entities())
        if (source.mesh) {
            auto& mesh = *c.world.get(id).mesh;
            mesh.lodModel.clear();
            mesh.lodDistance = mesh.cullDistance = mesh.nearFade = 0;
        }

    // One frozen scene and a fixed shadow footprint for every face and
    // bounce. Light lists are still culled against each cubemap face.
    clearFrame();
    gather(c, true);
    lights_.gather(c.world, textures_);
    pipeline_.resize({0, 0, n, n}, c.world, false, false);
    shadowMaps(c);
    Program shader(assets_, "world.vert", "world.frag", Program::Variant::DiffuseCapture);
    Projector integrator(n);
    std::vector<FieldSample> points(count);
    std::vector<Vec4> pixels(6 * n * n);
    std::optional<IrradianceField> previous;
    for (int pass = 0; pass < bounces; ++pass) {
        const BakePass bake{shader, previous ? &*previous : nullptr, grid.range()};
        for (size_t i = 0; i < count; ++i) {
            camera.eye = grid.point(i);
            for (int face = 0; face < 6; ++face) {
                camera.target = camera.eye + axes[face];
                camera.up = up[face];
                view(c, pipeline_.scene, camera.matrix(1.f), camera.eye, {}, &bake);
                pipeline_.scene.bind();
                glReadPixels(0, 0, n, n, GL_RGBA, GL_FLOAT, pixels.data() + face * n * n);
                checkGL("irradiance capture");
            }
            integrator.integrate(points[i], pixels, pass == 0);
        }
        if (pass + 1 < bounces) {
            if (!previous)
                previous.emplace();
            previous->upload(grid, points.data());
        }
    }
    float peak = 0;
    for (auto& point : points) {
        for (auto& coeff : point.sh) {
            coeff *= std::exp2(exposure);
            if (glm::any(glm::greaterThan(glm::abs(coeff), Vec4(65504))))
                throw std::runtime_error("irradiance out of range; reduce baking exposure");
        }
        const auto& mean = point.sh[0];
        peak = std::max({peak, mean.x, mean.y, mean.z});
    }
    clearFrame();
    glBindFramebuffer(GL_FRAMEBUFFER, 0);
    Bytes out(sizeof(FieldGrid) + count * sizeof(FieldSample));
    std::memcpy(out.data(), &grid, sizeof(FieldGrid));
    std::memcpy(out.data() + sizeof(FieldGrid), points.data(), count * sizeof(FieldSample));
    const auto ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
    report = {{"size", n},           {"frame", c.frame},   {"scene", c.world.name},
              {"grid", grid.counts}, {"bounces", bounces}, {"faces", count * 6 * bounces},
              {"maxMean", peak},     {"elapsedMs", ms}};
    return out;
}
} // namespace ifscape::render
