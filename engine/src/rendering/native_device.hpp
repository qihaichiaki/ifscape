#pragma once
#include "gl.hpp"

#ifndef __EMSCRIPTEN__
namespace ifscape::render {
// The loader supplies the common raster API. The Windows GL backend
// additionally requires compute and shader storage buffers.
struct NativeDevice {
    using Dispatch = void(GLAD_API_PTR*)(GLuint, GLuint, GLuint);
    using Barrier = void(GLAD_API_PTR*)(GLbitfield);
    using Storage2D = void(GLAD_API_PTR*)(GLenum, GLsizei, GLenum, GLsizei, GLsizei);
    using CopyImage = void(GLAD_API_PTR*)(GLuint, GLenum, GLint, GLint, GLint, GLint, GLuint, GLenum, GLint, GLint,
                                          GLint, GLint, GLsizei, GLsizei, GLsizei);
    Dispatch dispatch{};
    Barrier barrier{};
    Storage2D storage2D{};
    CopyImage copyImage{};
    static constexpr GLenum computeShader = 0x91B9;
    static constexpr GLenum storage = 0x90D2;
    static constexpr GLbitfield shaderStorageBarrier = 0x2000, bufferUpdateBarrier = 0x0200;
    bool compute{}, irradiance{};
    int major{}, minor{}, textureSize{}, storageBytes{}, samples{};
    std::string requested;
    Json describe() const;
};
void loadNativeDevice(GLADloadfunc load, std::string request);
const NativeDevice& device();
} // namespace ifscape::render
#endif
