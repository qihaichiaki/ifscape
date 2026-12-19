#pragma once
#include "animation/rig.hpp"
#include <cgltf.h>

namespace ifscape::animation {
using Document=std::unique_ptr<cgltf_data,decltype(&cgltf_free)>;
Document openDocument(Assets& assets,const std::string& name);
std::string normalized(const std::string& file);
void loadRig(Rig& rig,const cgltf_data& data);
} // namespace ifscape::animation
