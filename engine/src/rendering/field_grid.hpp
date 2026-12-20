#pragma once

#include "assets/assets.hpp"
#include <span>
#include <array>

namespace ifscape::render {
struct FieldGrid {
    std::array<char, 8> magic{'I', 'F', 'S', 'C', 'I', 'R', '0', '1'};
    std::array<uint32_t, 3> counts{};
    Vec3 origin{}, spacing{};
    uint32_t resolution = 16;
    static constexpr uint32_t limit = DiffuseGI::limit;
    size_t validate() const;
    // Returns the validated records, borrowed from Assets until upload.
    std::span<const uint8_t> read(Assets& assets, const std::string& file);
    Vec3 point(size_t index) const;
    float range() const { return 1.25f * glm::length(spacing); }
};

// Matches the std430 structure in irradiance.glsl. The visibility pair is
// the first two distance moments, each stored as a normalized unsigned short.
struct FieldSample {
    // Spare w components of rows 3..5 hold world-space relocation.
    // Row 6 flags a point rejected inside a solid.
    std::array<Vec4, 9> sh{};
    std::array<uint32_t, 16 * 16> visibility{};
};
} // namespace ifscape::render
