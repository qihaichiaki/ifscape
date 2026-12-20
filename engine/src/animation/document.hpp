#pragma once
#include "animation/rig.hpp"
#include <cgltf.h>

namespace ifscape::animation {
using Document=std::unique_ptr<cgltf_data,decltype(&cgltf_free)>;
Document openDocument(Assets& assets, const std::string& name, Rig* rig = nullptr);
Document readInlineDocument(std::span<const uint8_t>, const std::string& name, Rig&, Assets::Names&);
void loadLayout(NodeLayout& layout, const cgltf_data& data);
std::string normalized(const std::string& file);
void unpackFloats(const cgltf_accessor& accessor,std::span<float> out);
void loadMorphSlot(Rig& rig,const cgltf_node& node,size_t index);
void loadMorphTrack(Rig& rig,Clip& clip,const cgltf_animation_channel& channel,size_t index);
} // namespace ifscape::animation
