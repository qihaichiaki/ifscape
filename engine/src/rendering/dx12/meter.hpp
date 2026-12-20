#pragma once
#include "scene.hpp"
#include "surface.hpp"

namespace ifscape::render::dx12 {
// Exposure remains on the GPU. In development only, read the most recent
// completed frame on demand without making the player wait for the device.
class Meter {
    static constexpr size_t header = 4 * sizeof(float), length = header + 256 * 2 * sizeof(uint);
    struct StateBuffer {
        Resource buffer;
        View view;
#ifdef IFSCAPE_DEV
        Resource readings;
        struct Report {
            uint64_t fence{}, tick{};
        };
        std::array<Report, inFlight> reports{};
#endif
        explicit StateBuffer(Device&);
    };
    Device& d_;
    std::shared_ptr<StateBuffer> state_;
    Pipeline histogram_, adapt_;
    Camera3D camera_;
    const Context* context_{};
    uint64_t tick_{};
    float seconds_{};
    bool reset_{};
    uint samples_{};

  public:
    explicit Meter(Device& d) : d_(d) {}
    uint record(const Context&, Viewport, uint hdr, uint reconstructed, bool continuous);
    Json stats() const;
    size_t bytes() const { return state_ ? length : 0; }
};
} // namespace ifscape::render::dx12
