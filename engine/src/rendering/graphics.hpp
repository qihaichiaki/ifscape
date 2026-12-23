#pragma once
#include "assets/assets.hpp"
#include <array>
#include <functional>
#include <span>

namespace ifscape {
struct Viewport {
    int x, y, width, height;
    static Viewport fit(int width,int height,int logicalWidth,int logicalHeight);
    Vec2 map(Vec2 screen,int logicalWidth,int logicalHeight) const;
};

#ifdef IFSCAPE_DEV
// Empty id means no selectable entity. Coordinates are logical, top-left.
struct Pick {
    std::string id;
    Rect bounds;
    Json surface = nullptr;
    Json coverage = Json::array();
    // Explicit screen-space bounds are geometric hints, never GPU surfaces.
    Json region = nullptr;
    Json regionCandidates = Json::array();
};
#endif

// Optional diagnostic output. Pass names are literals owned by the backend.
// A backend without hardware timestamps can still report CPU submission.
struct FrameSample {
    struct Phase {
        const char* name{};
        double cpuMs{}, gpuMs{};
    };
    struct Memory {
        uint64_t buffers{}, textures{}, targets{}, acceleration{}, upload{}, readback{};
        uint64_t objects{}, current{}, peak{}, budget{}, localUsage{};
    } memory;
    std::array<Phase, 48> phases{};
    size_t count{};
    int timestampBits{};
    bool gpuValid{};
    double waitMs{}, readbackMs{};
};

// Measure resident level zero, independent of the device limit, selected
// mip or file encoding. Backends pass each allocation once, without aliases.
struct TextureStats {
    size_t bytes{}, count{};
    int width{}, height{};

    void add(int w, int h, size_t allocation) {
        bytes += allocation;
        const size_t area = size_t(w) * h, largest = size_t(width) * height;
        if (area > largest || (area == largest && w > width)) {
            width = w;
            height = h;
            count = 0;
        }
        if (width == w && height == h)
            ++count;
    }
    void describe(Json& out) const {
        out["textureBytesEstimate"] = bytes;
        out["largestTexture"] = {{"width", width}, {"height", height}, {"count", count}};
    }
};

// The simulation does not need a window, a GPU, or a renderer to exist.
struct Graphics {
    virtual ~Graphics() = default;
    virtual void prepare(const Context& ctx,const Json& preload) = 0;
    virtual void trim(const Assets::Names&) {}
    virtual void prefetch(const std::vector<MediaHint>&, size_t) {}
    virtual bool supportsSubframes() const { return false; }
    // CPU presentation history only. Never submit a draw or advance gameplay.
    virtual void retainPrevious(const Context&) {}
    virtual void draw(const Context& ctx, int width, int height, bool finish, FrameSample* sample = nullptr,
                      bool continuous = false, float fraction = -1) = 0;
    virtual Bytes capture() const = 0;
    // Own a copy of this frame, without retaining a renderer or GL context.
    // The player can encode it after a short timing-sensitive interval.
    virtual std::function<Bytes()> deferPng() const { return {}; }
#ifndef IFSCAPE_RELEASE
#ifndef __EMSCRIPTEN__
    // A native authoring operation. The runtime never filters probes at play time.
    virtual Bytes probe(const Context&,const Json&,Json&) { return {}; }
#endif
#endif
#ifdef IFSCAPE_DEV
    // The draw callback submits the ordinary frame exactly once. A
    // supporting backend exposes additional planes only to this sink.
    using SurfaceSink = std::function<void(const Json&, std::span<const uint8_t>)>;
    using SurfacePoints = std::span<const std::array<int, 2>>;
    virtual void surfaceCapture(const Context&, SurfacePoints, const std::function<void()>&, const SurfaceSink&) {
        throw std::runtime_error("surface capture unavailable on the active renderer");
    }
    // False means no frame of the requested dimensions is available.
    virtual bool readPixels(int, int, std::span<uint8_t>) const { return false; }
    // Explicit authoring readback. Ordinary lighting statistics never wait on the GPU.
    virtual void describeField(Json&) {}
    virtual Pick pick(const Context&,Vec2,int,int,std::optional<Rect> =std::nullopt) { return {}; }
    virtual void reviewImages(const Bytes&,const Bytes&) {}
#endif
    virtual Json stats() const = 0;
    virtual int drawCalls() const = 0;
};
using GraphicsFactory = std::function<std::unique_ptr<Graphics>(Assets&)>;
} // namespace ifscape
