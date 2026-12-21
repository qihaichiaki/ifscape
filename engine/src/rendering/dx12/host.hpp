#pragma once
#include "rendering/graphics.hpp"

namespace ifscape::render::dx12 {
// One queue and one optional swap chain per native window. Hot reload can
// construct a candidate renderer while the current scene is still alive.
struct Host {
    virtual ~Host() = default;
    virtual std::unique_ptr<Graphics> renderer(Assets&) = 0;
    virtual void waitForFrame() = 0;
    virtual void present(bool lowLatency) = 0;
    virtual size_t renderers() const = 0;
};
// Automatic selection returns an empty host when no suitable ray-tracing
// adapter exists. Initialization and rendering errors always propagate.
std::unique_ptr<Host> open(void* hwnd, bool automatic);
} // namespace ifscape::render::dx12
