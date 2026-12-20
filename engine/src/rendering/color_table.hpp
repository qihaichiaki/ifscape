#pragma once
#include "assets/assets.hpp"
#include <cmath>
#include <cstring>
#include <span>
#include <stdexcept>

namespace ifscape::render {
// Immutable RGBA16F volume. The returned view belongs to the asset
// store and is consumed immediately by the active graphics backend.
struct ColorTable {
    int side{};
    bool linear{};
    Vec3 low{}, high{};
    size_t bytes() const { return size_t(side) * side * side * 8; }

    std::span<const uint8_t> read(Assets& assets, const std::string& file) {
        constexpr size_t header = 40;
        const auto& data = assets.bytes(file, header + 65 * 65 * 65 * 8);
        const auto require = [&](bool valid) {
            if (!valid)
                throw std::runtime_error(file + ": invalid Ifscape look");
        };
        require(data.size() >= header && !std::memcmp(data.data(), "IFLOOK01", 8));
        uint32_t edge, space;
        float bounds[6];
        std::memcpy(&edge, data.data() + 8, 4);
        std::memcpy(&space, data.data() + 12, 4);
        std::memcpy(bounds, data.data() + 16, sizeof(bounds));
        require(edge >= 2 && edge <= 65 && space <= 1 && data.size() == header + edge * edge * edge * 8);
        for (int i = 0; i < 3; ++i)
            require(std::abs(bounds[i]) <= 65504 && std::abs(bounds[i + 3]) <= 65504 &&
                    double(bounds[i + 3]) - bounds[i] >= 1.e-6);
        for (size_t i = header + 1; i < data.size(); i += 2)
            require((data[i] & 0x7c) != 0x7c);
        low = {bounds[0], bounds[1], bounds[2]};
        high = {bounds[3], bounds[4], bounds[5]};
        side = int(edge);
        linear = space == 1;

        return {data.data() + header, bytes()};
    }
};
inline Vec4 colorBalance(const Environment& env) {
    // The two axes act in stops. Normalize a neutral patch to keep its
    // luminance stable as the color of the white point changes.
    Vec3 gains(1);
    if (env.warmth != 0 || env.tint != 0) {
        gains =
            glm::exp2(Vec3(.65f * env.warmth + .2f * env.tint, -.45f * env.tint, -.7f * env.warmth + .2f * env.tint));
        gains /= glm::dot(gains, Vec3(.2126f, .7152f, .0722f));
    }

    return Vec4(gains, env.contrast);
}
} // namespace ifscape::render
