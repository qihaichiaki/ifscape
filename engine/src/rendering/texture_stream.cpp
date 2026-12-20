#include "texture_stream.hpp"
#include "native_device.hpp"
#include <algorithm>

namespace ifscape::render {
#ifndef __EMSCRIPTEN__
void TextureStream::before() {
    checkGL("before stream upload");
}
bool TextureStream::allocate(Upload& out, bool repeat) {
    if (out.width > device().textureSize || out.height > device().textureSize)
        return false;
    if (!out.levels.empty() && !device().storage2D)
        return false;
    auto& t = out.texture;
    t.width = out.width;
    t.height = out.height;
    t.bytes = out.bytes;
    t.nearest = out.nearest;
    t.bind();
    if (device().storage2D)
        device().storage2D(GL_TEXTURE_2D, out.mipCount, out.levels.empty() ? GL_RGBA8 : bc7::format, t.width, t.height);
    else
        for (int i = 0; i < out.mipCount; ++i)
            glTexImage2D(GL_TEXTURE_2D, i, GL_RGBA8, std::max(1, t.width >> i), std::max(1, t.height >> i), 0, GL_RGBA,
                         GL_UNSIGNED_BYTE, nullptr);
    t.filters(repeat, !t.nearest);
    checkGL("stream storage");
    return true;
}
void TextureStream::copy(Upload& out, int width, int rows, const uint8_t* pixels, size_t bytes) {
    out.texture.bind();
    if (out.levels.empty())
        glTexSubImage2D(GL_TEXTURE_2D, 0, 0, out.row, width, rows, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
    else
        glCompressedTexSubImage2D(GL_TEXTURE_2D, GLint(out.level), 0, out.row, width, rows, bc7::format, GLsizei(bytes),
                                  pixels);
    checkGL("stream upload");
}
void TextureStream::complete(Upload& out) {
    if (out.levels.empty() && !out.nearest) {
        glGenerateMipmap(GL_TEXTURE_2D);
        checkGL("stream mips");
    }
}
#endif
void Textures::prefetch(const std::vector<MediaHint>& hints, size_t limit) {
#ifndef __EMSCRIPTEN__
    if (!stream_ && !hints.empty())
        stream_ = std::make_unique<TextureStream>(assets_);
    if (stream_)
        stream_->plan(hints, limit, [this](const MediaHint& hint) { return warmPath(hint); });
#else
    (void)hints;
    (void)limit;
#endif
}
bool Textures::pump() {
#ifndef __EMSCRIPTEN__
    return stream_ && stream_->pump(pixelArt);
#else
    return false;
#endif
}
void Textures::describeStream(Json& result) const {
#ifndef __EMSCRIPTEN__
    if (stream_)
        result["stream"] = stream_->stats();
#else
    (void)result;
#endif
}
} // namespace ifscape::render
