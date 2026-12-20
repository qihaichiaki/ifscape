#pragma once
#include "graphics.hpp"

namespace ifscape::render {
Vec3 radiance(Vec3 srgb);
bool needsStage(const Context&);
// Tightly packed RGBA8, top-left origin. The closure owns its pixels.
std::function<Bytes()> encodeFrame(Bytes raw, int width, int height);
} // namespace ifscape::render
