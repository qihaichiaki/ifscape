#pragma once

#include "gl.hpp"
#include <array>

namespace ifscape::render {
struct FieldGrid {
    std::array<char, 8> magic{'I', 'F', 'S', 'C', 'I', 'R', '0', '1'};
    std::array<uint32_t, 3> counts{};
    Vec3 origin{}, spacing{};
    uint32_t resolution = 16;
    static constexpr uint32_t limit = 8192;
    size_t validate() const;
    Vec3 point(size_t index) const;
    float range() const { return 1.25f * glm::length(spacing); }
};

// Matches the std430 structure in irradiance.glsl. The visibility pair is
// the first two distance moments, each stored as a normalized unsigned short.
struct FieldSample {
    std::array<Vec4, 9> sh{};
    std::array<uint32_t, 16 * 16> visibility{};
};

class IrradianceField {
  public:
    static bool supported();
    IrradianceField() = default;
    IrradianceField(Assets& assets, const std::string& file);
    void upload(const FieldGrid& shape, const void* source);
    void bind(Program& program, const Environment& env) const;
    size_t bytes() const { return bytes_; }
    const FieldGrid& grid() const { return grid_; }

  private:
    FieldGrid grid_;
    Buffer data_;
    size_t bytes_{};
};
} // namespace ifscape::render
