#pragma once

#include <ifscape/collision3d.hpp>
#include <cgltf.h>
#include <span>

namespace ifscape {
void bindTerrain(CollisionMesh3D& mesh, const cgltf_material& source, uint32_t slot, const Mat4& node,
                 std::span<const float> positions);
} // namespace ifscape
