#pragma once
#include "scene.hpp"

namespace ifscape::render::dx12 {
struct TransportBindings {
    GpuAddress draws, bones, shapes, lights, probes, acceleration;
    void bind(Device&) const;
};
struct TransportBuffer {
    TransportBuffer(Device&, size_t byteCount);
    Resource data;
    View view;
    size_t bytes;
};
struct FieldBuffer : TransportBuffer {
    FieldBuffer(Device& d, size_t count) : TransportBuffer(d, count * sizeof(FieldSample)) {}
};
// Mirrors b1 words 4..15. A retained cell reads the previous buffer at cell + shift.
struct FieldUpdate {
    std::array<int, 3> shift{};
    uint period = 1;
    std::array<int, 3> offset{};
    uint band{};
    Vec3 anchor{};
    uint live{};
};
static_assert(sizeof(FieldUpdate) == 12 * sizeof(uint));

class Transport {
  public:
    explicit Transport(Device&);
    struct Tap {
        Vec4 direction;
        std::array<float, 12> factors{};
    };
    static std::vector<Tap> quadrature(uint count, uint phase = 0);
    static void configure(SceneData&, const FieldGrid&, float bias);
    void project(const SceneData&, const TransportBindings&, const FieldBuffer&, GpuAddress table,
                 State from = D3D12_RESOURCE_STATE_COMMON, uint phase = 0, uint phases = 1, float memory = 0,
                 const FieldUpdate& update = {});

  private:
    Device& d_;
    Pipeline shaders_[2];
};
} // namespace ifscape::render::dx12
