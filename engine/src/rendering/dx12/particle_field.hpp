#pragma once
#include "scene.hpp"

namespace ifscape::render::dx12 {
#include "shaders/particle_data.hlsli"

class ParticleStream {
  public:
    explicit ParticleStream(Device& device) : d_(device) {}
    void gather(const Context&, Images&, uint immediate, bool enabled, Presentation&);
    bool active() const { return !layers_.empty(); }
    void build(GpuAddress frame, GpuAddress cpu, Vec3 forward);
    void draw();
    void describe(Json&) const;

  private:
    struct Buffers {
        Resource billboards, keys[2], scratch;
        uint capacity{};
        size_t bytes{};
    };
    struct Counter {
        Resource readback;
        uint64_t fence{};
        uint candidates{};
    };
    Device& d_;
    std::vector<ParticleLayer> layers_;
    std::shared_ptr<Buffers> buffers_;
    Pipeline spawn_, rank_, scan_, scatter_;
    ComPtr<ID3D12CommandSignature> draw_;
    std::array<Counter, inFlight> counters_{};
    uint cursor_{}, immediate_{}, candidates_{};
    uint64_t dropped_{};
    void allocate();
    void prepare();
};
} // namespace ifscape::render::dx12
