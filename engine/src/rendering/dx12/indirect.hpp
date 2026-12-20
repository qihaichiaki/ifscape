#pragma once
#include "scene.hpp"
#include <optional>

namespace ifscape::render::dx12 {
struct DepthChain {
    uint pitch{}, rows{};
    GpuAddress address{};
};
// Index-buffer view (16), draw ID and surface error (8), indexed draw (20).
// The GPU supplies the per-view instance counts. No render-thread map of
// the visibility list or readback of a counter is needed for the draw.
class Indirect {
    Device& d_;
    ComPtr<ID3D12CommandSignature> signature_;
    Pipeline prepare_, place_, clusters_;
    uint clusterBase_{}, clusterLimit_{};
    struct Lists {
        Resource commands, visible;
        size_t commandBytes{}, visibleBytes{};
    };
    std::shared_ptr<Lists> lists_;
    struct Counts {
        uint draws{}, objects{}, placements{}, triangles{}, occluded{}, saved{}, clusterDraws{}, clusterTriangles{};
    };
    struct Result {
        Resource cpu;
        uint64_t ready{};
    };
    std::array<Result, inFlight> results_;
    unsigned cursor_{};
    void capacity(size_t commands, size_t visible);
    std::optional<Counts> counts(uint64_t since) const;

  public:
    explicit Indirect(Device&);
    void build(const Scene&, GpuAddress frame, GpuAddress draws, DepthChain depth = {});
    int execute(uint first, uint count);
    std::optional<uint> savedSince(uint64_t fence) const;
    GpuAddress visible() const { return lists_->visible->GetGPUVirtualAddress(); }
    void stats(Json&) const;
};
} // namespace ifscape::render::dx12
