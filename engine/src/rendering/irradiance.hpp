#pragma once

#include "gl.hpp"
#include "field_grid.hpp"

namespace ifscape::render {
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
