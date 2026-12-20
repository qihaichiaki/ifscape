#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape::render {
// OpenGL cube order, shared by reflection and diffuse captures and local
// shadow cameras. Raster row zero is the lower edge of the face.
inline constexpr Vec3 cubeAxes[] = {{1, 0, 0}, {-1, 0, 0}, {0, 1, 0}, {0, -1, 0}, {0, 0, 1}, {0, 0, -1}};
inline constexpr Vec3 cubeUp[] = {{0, -1, 0}, {0, -1, 0}, {0, 0, 1}, {0, 0, -1}, {0, -1, 0}, {0, -1, 0}};
} // namespace ifscape::render
