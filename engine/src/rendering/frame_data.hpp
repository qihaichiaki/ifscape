#pragma once
#include "graphics.hpp"

namespace ifscape::render {
Vec3 radiance(Vec3 srgb);
bool needsStage(const Context&);
// Both the editor's mapping and the PNG encoder consume the same tightly
// packed RGBA8 frame, top row first. Only copyPixels touches the GPU.
class FrameRenderer : public Graphics {
  public:
    Bytes capture() const final { return deferPng()(); }
    std::function<Bytes()> deferPng() const final;
#ifdef IFSCAPE_DEV
    bool readPixels(int width, int height, std::span<uint8_t> target) const final;
#endif
  private:
    virtual std::pair<int, int> frameSize() const = 0;
    virtual void copyPixels(std::span<uint8_t> target) const = 0;
};
} // namespace ifscape::render
