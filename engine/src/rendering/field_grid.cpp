#include "field_grid.hpp"
#include <bit>
#include <cmath>
#include <cstring>
#include <stdexcept>

namespace ifscape::render {
static_assert(sizeof(FieldGrid) == 48 && sizeof(FieldSample) == 1168 && std::endian::native == std::endian::little);

size_t FieldGrid::validate() const {
    if (magic != FieldGrid{}.magic || resolution != 16)
        throw std::invalid_argument("unsupported .irradiance format");
    size_t probes = 1;
    for (int i = 0; i < 3; ++i) {
        if (!counts[i] || counts[i] > 128 || !(std::abs(origin[i]) <= 1.e5f) ||
            !(spacing[i] >= .025f && spacing[i] <= 100.f))
            throw std::invalid_argument("invalid irradiance grid, origin or spacing");
        probes *= counts[i];
    }
    if (probes > limit)
        throw std::invalid_argument("irradiance volume exceeds 8192 samples");
    return probes;
}
Vec3 FieldGrid::point(size_t index) const {
    return origin + spacing * Vec3(float(index % counts[0]), float(index / counts[0] % counts[1]),
                                   float(index / (counts[0] * counts[1])));
}
std::span<const uint8_t> FieldGrid::read(Assets& assets, const std::string& file) {
    const auto& bytes = assets.bytes(file, sizeof(FieldGrid) + FieldGrid::limit * sizeof(FieldSample));
    try {
        if (bytes.size() < sizeof(FieldGrid))
            throw std::invalid_argument("truncated .irradiance header");
        FieldGrid shape;
        std::memcpy(&shape, bytes.data(), sizeof(shape));
        const size_t count = shape.validate();
        if (bytes.size() != sizeof(shape) + count * sizeof(FieldSample))
            throw std::invalid_argument("invalid .irradiance data length");
        const auto* records = bytes.data() + sizeof(shape);
        for (size_t i = 0; i < count; ++i) {
            std::array<float, 36> values;
            std::memcpy(values.data(), records + i * sizeof(FieldSample), sizeof(values));
            for (const float coefficient : values)
                if (!(std::abs(coefficient) <= 65504.f))
                    throw std::invalid_argument("invalid .irradiance coefficient");
        }
        *this = shape;
        return {records, count * sizeof(FieldSample)};
    } catch (const std::exception& error) {
        throw std::runtime_error(file + ": " + error.what());
    }
}
} // namespace ifscape::render
