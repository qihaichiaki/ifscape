#pragma once
#include "transport.hpp"

namespace ifscape::render::dx12 {
class Caustics {
    Device& d_;
    std::shared_ptr<TransportBuffer> table_;
    Pipeline clear_, trace_;
    uint side_{};
    float spacing_{};
    bool requested_{};

  public:
    explicit Caustics(Device& d) : d_(d) {}
    void plan(const Environment&, Scene&, bool tracing);
    void render(GpuAddress, const TransportBindings&);
    size_t bytes() const { return table_ ? table_->bytes : 0; }
    Json stats() const;
};
} // namespace ifscape::render::dx12
