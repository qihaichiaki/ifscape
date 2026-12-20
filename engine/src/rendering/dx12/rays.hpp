#pragma once
#include "scene.hpp"

namespace ifscape::render::dx12 {
// Bottom-level storage is shared by instances of immutable geometry.
// Deformed meshes use the exact current pose and a separate transient arena.
class RayScene {
    Device& d_;
    Pipeline deform_, descriptors_;
    struct Storage {
        Resource resource;
        size_t size{};
        GpuAddress address() const { return resource->GetGPUVirtualAddress(); }
    };
    using Store = std::shared_ptr<Storage>;
    Store scratch_, top_, instances_, vertices_, moving_;
    struct Block {
        Store storage;
        size_t used{};
    };
    std::vector<Block> blocks_;
    std::map<GpuAddress, GpuAddress> cached_;
    struct Task {
        uint draw;
        size_t scratch;
        size_t offset;
        bool dynamic;
    };
    struct InstanceKey {
        Mat4 object, node;
        uint4 identity;
        uint4 stream;
        Vec4 distances, eye;
        bool operator==(const InstanceKey&) const = default;
    };
    std::vector<InstanceKey> previous_, current_;
    std::vector<Task> pending_;
    std::vector<PlacementJob> motion_;
    struct Size {
        size_t output, scratch;
    };
    std::map<std::tuple<uint, uint, bool>, Size> sizes_;
    uint64_t residency_{};
    uint count_{}, skinned_{}, rigid_{}, reused_{}, vertexCount_{}, windProxies_{};
    bool unchanged_{};
    Store storage(size_t, bool as);
    void ensure(Store&, size_t, bool as = false);
    GpuAddress allocateStatic(size_t);
    Size bottomSize(const DrawData&, bool dynamic);
    void bottom(const DrawData&, const Task&);
    void fill(const Scene&, GpuAddress, GpuAddress, GpuAddress, GpuAddress);

  public:
    explicit RayScene(Device&);
    bool plan(Scene&);
    GpuAddress build(const Scene&, GpuAddress frame, GpuAddress draws, GpuAddress bones, GpuAddress morphs);
    Json stats() const;
};
} // namespace ifscape::render::dx12
