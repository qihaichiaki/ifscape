#pragma once
#include "assets.hpp"
#include <functional>

namespace ifscape {
struct Viewport {
    int x, y, width, height;
    static Viewport fit(int width,int height,int logicalWidth,int logicalHeight);
    Vec2 map(Vec2 screen,int logicalWidth,int logicalHeight) const;
};

// The simulation does not need a window, a GPU, or a renderer to exist.
struct Graphics {
    virtual ~Graphics() = default;
    virtual void prepare(const Context& ctx,const Json& preload) = 0;
    virtual void draw(const Context& ctx,int width,int height,bool finish) = 0;
    virtual Bytes capture() const = 0;
    virtual Json stats() const = 0;
    virtual int drawCalls() const = 0;
};
using GraphicsFactory = std::function<std::unique_ptr<Graphics>(Assets&)>;
} // namespace ifscape
