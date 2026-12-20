#pragma once
#include "gl.hpp"
#ifndef __EMSCRIPTEN__
#include "image_stream.hpp"

namespace ifscape::render {
namespace bc7 {
inline constexpr GLenum format = 0x8e8c;
} // namespace bc7

class TextureStream final : public ImageStream<Texture> {
  public:
    using ImageStream::ImageStream;

  private:
    void before() override;
    bool allocate(Upload&, bool) override;
    void copy(Upload&, int width, int rows, const uint8_t*, size_t) override;
    void complete(Upload&) override;
};
} // namespace ifscape::render
#endif
