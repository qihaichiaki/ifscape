#include "native_device.hpp"
#include <stdexcept>

namespace ifscape::render {
namespace {
thread_local NativeDevice current;
int limit(GLenum token) {
    GLint value{};
    glGetIntegerv(token, &value);
    return value;
}
} // namespace
const NativeDevice& device() {
    return current;
}

void loadNativeDevice(GLADloadfunc load, std::string request, bool modern) {
    if (!gladLoadGL(load))
        throw std::runtime_error("GLAD initialization failed");
    current = {};
    current.requested = std::move(request);
    current.major = limit(GL_MAJOR_VERSION);
    current.minor = limit(GL_MINOR_VERSION);
    current.textureSize = limit(GL_MAX_TEXTURE_SIZE);
    current.samples = limit(GL_MAX_SAMPLES);
    if (modern && current.major * 10 + current.minor >= 43) {
        // ARB_compute_shader and ARB_shader_storage_buffer_object, core 4.3.
        current.dispatch = reinterpret_cast<NativeDevice::Dispatch>(load("glDispatchCompute"));
        current.storage2D = reinterpret_cast<NativeDevice::Storage2D>(load("glTexStorage2D"));
        current.barrier = reinterpret_cast<NativeDevice::Barrier>(load("glMemoryBarrier"));
        current.copyImage = reinterpret_cast<NativeDevice::CopyImage>(load("glCopyImageSubData"));
        current.storageBytes = limit(0x90DE); // MAX_SHADER_STORAGE_BLOCK_SIZE
        current.compute = current.dispatch && current.barrier && current.storageBytes >= 16 * 1024 * 1024 &&
                          limit(0x90DA) >= 2 && limit(0x90DB) >= 4 && limit(0x90DD) >= 4;
        current.irradiance = current.compute && limit(0x90DA) >= 3;
    }
    if (current.requested == "gl43" && !current.compute)
        throw std::runtime_error("The gl43 path requires native OpenGL 4.3 compute and shader storage buffers.");
    checkGL("native graphics capabilities");
}

Json NativeDevice::describe() const {
    return {
        {"backend", "OpenGL"},      {"path", compute ? "gl43" : "gl33"}, {"requested", requested}, {"major", major},
        {"minor", minor},           {"maxTextureSize", textureSize},     {"maxSamples", samples},  {"compute", compute},
        {"irradiance", irradiance}, {"maxStorageBytes", storageBytes}};
}
} // namespace ifscape::render
