#include "irradiance.hpp"
#include "native_device.hpp"
#include "stage.hpp"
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
bool IrradianceField::supported() {
#ifdef __EMSCRIPTEN__
    return false;
#else
    return device().irradiance;
#endif
}
IrradianceField::IrradianceField(Assets& assets, const std::string& file) {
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
        upload(shape, records);
    } catch (const std::exception& error) {
        throw std::runtime_error(file + ": " + error.what());
    }
}
void IrradianceField::upload(const FieldGrid& shape, const void* source) {
    bytes_ = shape.validate() * sizeof(FieldSample);
    grid_ = shape;
#ifndef __EMSCRIPTEN__
    glBindBuffer(NativeDevice::storage, data_.id());
    glBufferData(NativeDevice::storage, GLsizeiptr(bytes_), source, GL_STATIC_DRAW);
    glBindBuffer(NativeDevice::storage, 0);
    checkGL("irradiance field upload");
#else
    (void)source;
#endif
}
void IrradianceField::bind(Program& program, const Environment& env) const {
#ifndef __EMSCRIPTEN__
    glBindBufferBase(NativeDevice::storage, 2, data_.id());
    program.set("fieldOrigin", grid_.origin);
    program.set("fieldSpacing", grid_.spacing);
    const auto& n = grid_.counts;
    program.set("fieldDimensions", Vec3(float(n[0]), float(n[1]), float(n[2])));
    program.set("fieldSettings",
                Vec4(env.irradianceBlend, env.irradianceIntensity, env.irradianceBias, 1.f / grid_.range()));
#else
    (void)program;
    (void)env;
#endif
}

const IrradianceField* Stage::field(const std::string& file) {
    if (file.empty() || !IrradianceField::supported())
        return nullptr;
    return &fields_.try_emplace(file, assets_, file).first->second;
}
Json Stage::fieldStats() const {
    size_t bytes = 0;
    for (const auto& [name, map] : fields_)
        bytes += map.bytes();
    Json result = {{"supported", IrradianceField::supported()},
                   {"requested", fieldRequested_},
                   {"enabled", activeField_ != nullptr},
                   {"gpuBytes", bytes},
                   {"volumes", fields_.size()}};
    if (activeField_) {
        const auto& shape = activeField_->grid();
        result["grid"] = shape.counts;
        result["samples"] = shape.validate();
        result["spacing"] = {shape.spacing.x, shape.spacing.y, shape.spacing.z};
        result["origin"] = {shape.origin.x, shape.origin.y, shape.origin.z};
    }
    return result;
}
} // namespace ifscape::render
