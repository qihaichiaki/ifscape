#pragma once
#include "images.hpp"
#include "scene.hpp"

namespace ifscape::render::dx12 {
class Effects {
    struct Billboard {
        Vec4 centerSize;
        Vec4 color;
        Vec4 streakAngle;
        Vec4 metadata;
        Vec4 uv;
    };
    struct Edge {
        Vec4 left, right, low, high;
    };
    struct Span {
        Edge a, b;
    };
    Device& d_;
    Images& images_;
    std::array<Pipeline, 2> sprites_, trails_;
    std::vector<Billboard> billboards_;
    std::vector<Span> spans_;
    Vec3 right_{}, up_{};
    uint additive_{}, soft_{}, animated_{};

  public:
    Effects(Device& d, Images& images) : d_(d), images_(images) {}
    void gather(const Context&);
    bool active() const { return !billboards_.empty() || !spans_.empty(); }
    int render(CpuView hdr, uint depth, CpuView focus);
    Json stats() const;
};
} // namespace ifscape::render::dx12
