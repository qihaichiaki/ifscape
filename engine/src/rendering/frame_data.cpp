#include "frame_data.hpp"
#include <stb_image_write.h>
#include <algorithm>
#include <stdexcept>

namespace ifscape::render {
namespace {
void pngWrite(void* user, void* pixels, int length) {
    auto& result = *static_cast<Bytes*>(user);
    auto* p = static_cast<uint8_t*>(pixels);
    result.insert(result.end(), p, p + length);
}
} // namespace
Vec3 radiance(Vec3 c) {
    c = glm::max(c, Vec3(0));
    return glm::mix(c / 12.92f, glm::pow((c + .055f) / 1.055f, Vec3(2.4f)), glm::greaterThan(c, Vec3(.04045f)));
}
bool needsStage(const Context& c) {
    const auto& sky = c.world.environment;
    if (c.world.ocean || !c.trails.empty() || sky.clouds > 0 || sky.stars > 0 || sky.moon > 0 || sky.nebula > 0 ||
        sky.aurora > 0 || sky.mistDensity > 0 || !sky.ibl.empty())
        return true;
    for (const auto& [id, e] : c.world.entities())
        if (e.mesh)
            return true;
    return std::any_of(c.particles.begin(), c.particles.end(),
                       [](const Particle& p) { return p.in3D && (p.glow > 0 || !p.model.empty()); });
}
#ifdef IFSCAPE_DEV
bool FrameRenderer::readPixels(int width, int height, std::span<uint8_t> target) const {
    if (width <= 0 || height <= 0 || frameSize() != std::pair{width, height} ||
        target.size() != size_t(width) * height * 4)
        return false;
    copyPixels(target);
    return true;
}
#endif
std::function<Bytes()> FrameRenderer::deferPng() const {
    const auto [width, height] = frameSize();
    if (width <= 0 || height <= 0)
        throw std::runtime_error("invalid frame dimensions");
    const size_t row = size_t(width) * 4;
    Bytes raw(row * height);
    copyPixels(raw);
    return [raw = std::move(raw), width, height, row] {
        Bytes png;
        if (!stbi_write_png_to_func(pngWrite, &png, width, height, 4, raw.data(), int(row)))
            throw std::runtime_error("PNG encoding failed");
        return png;
    };
}
} // namespace ifscape::render
