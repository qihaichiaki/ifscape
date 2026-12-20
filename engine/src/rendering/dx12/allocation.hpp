#pragma once
#include "rendering/graphics.hpp"
#include <windows.h>
#include <d3d12.h>
#include <memory>

namespace ifscape::render::dx12 {
// Exactly one owner for each D3D12 allocation. Retiring a shared model or
// render target defers its last release, so it still counts against the
// budget until the corresponding fence is complete.
enum class Pool : unsigned { Buffers, Textures, Targets, Acceleration, Upload, Readback, Count };
struct Allocations {
    struct Group {
        uint64_t bytes{}, count{};
    };
    std::array<Group, size_t(Pool::Count)> groups{};
    uint64_t current{}, peak{};
    void add(Pool pool, uint64_t n) noexcept {
        auto& g = groups[size_t(pool)];
        ++g.count;
        g.bytes += n;
        if (pool < Pool::Upload) {
            current += n;
            if (current > peak)
                peak = current;
        }
    }
    void remove(Pool pool, uint64_t n) noexcept {
        auto& g = groups[size_t(pool)];
        --g.count;
        g.bytes -= n;
        if (pool < Pool::Upload)
            current -= n;
    }
    FrameSample::Memory snapshot() const;
};
class Resource {
    struct Release {
        Allocations* owner;
        Pool pool;
        uint64_t bytes;
        void operator()(ID3D12Resource* p) const noexcept {
            p->Release();
            owner->remove(pool, bytes);
        }
    };
    std::unique_ptr<ID3D12Resource, Release> ptr_{nullptr, Release{}};

  public:
    Resource() = default;
    Resource(ID3D12Resource* p, Allocations& owner, Pool pool, uint64_t bytes) noexcept
        : ptr_(p, Release{&owner, pool, bytes}) {
        owner.add(pool, bytes);
    }
    explicit operator bool() const { return bool(ptr_); }
    ID3D12Resource* Get() const { return ptr_.get(); }
    ID3D12Resource* operator->() const { return ptr_.get(); }
};
} // namespace ifscape::render::dx12
