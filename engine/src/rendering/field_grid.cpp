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
    return DiffuseGI{origin, counts, spacing}.samples();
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
            for (int axis = 0; axis < 3; ++axis)
                if (std::abs(values[15 + axis * 4]) > .46f * shape.spacing[axis])
                    throw std::invalid_argument("invalid .irradiance placement");
            if (values[27] != 0 && values[27] != 1)
                throw std::invalid_argument("invalid .irradiance rejection flag");
        }
        *this = shape;
        return {records, count * sizeof(FieldSample)};
    } catch (const std::exception& error) {
        throw std::runtime_error(file + ": " + error.what());
    }
}
} // namespace ifscape::render
