#pragma once
#include "images.hpp"
#include "scene.hpp"
#include "particle_field.hpp"

namespace ifscape::render::dx12 {
class Effects {
    struct Edge {
        Vec4 left, right, low, high;
    };
    struct Span {
        Edge a, b;
    };
    Device& d_;
    Images& images_;
    std::array<Pipeline, 2> sprites_, trails_, sorted_;
    ParticleStream particles_;
    std::vector<Billboard> billboards_;
    std::vector<Span> spans_;
    Vec3 right_{}, up_{}, forward_{};
    uint additive_{}, soft_{}, animated_{};

  public:
    Effects(Device& d, Images& images) : d_(d), images_(images), particles_(d) {}
    void gather(const Context&, bool fields, Presentation&);
    bool active() const { return particles_.active() || !billboards_.empty() || !spans_.empty(); }
    int render(CpuView hdr, uint depth, CpuView focus, GpuAddress frame);
    Json stats() const;
};
} // namespace ifscape::render::dx12
