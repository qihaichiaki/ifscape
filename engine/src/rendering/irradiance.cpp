#include "irradiance.hpp"
#include "native_device.hpp"
#include "stage.hpp"
#include <stdexcept>

namespace ifscape::render {
bool IrradianceField::supported() {
#ifdef __EMSCRIPTEN__
    return false;
#else
    return device().irradiance;
#endif
}
IrradianceField::IrradianceField(Assets& assets, const std::string& file) {
    FieldGrid grid;
    const auto data = grid.read(assets, file);
    upload(grid, data.data());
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
