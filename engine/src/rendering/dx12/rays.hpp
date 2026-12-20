#pragma once
#include "scene.hpp"

namespace ifscape::render::dx12 {
// Bottom-level storage is shared by instances of immutable geometry.
// Stable skin sections retain updateable BLASes. Other deformations
// use the same exact vertex stream and a transient arena.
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
    struct Slice {
        Store storage;
        GpuAddress address{};
        size_t bytes{};
    };
    // Occupied slices are keyed by the source index address. Free
    // slices are ordered by destination address to join adjacent holes.
    struct Pool {
        std::map<GpuAddress, Slice> free;
        size_t reserved{}, occupied{};
    };
    Pool rigidPool_, skinPool_;
    std::map<GpuAddress, Slice> cached_;
    std::map<GpuAddress, std::weak_ptr<RawBuffer>> speculative_;
    uint64_t built_{}, freed_{};
    uint64_t prefetched_{}, hits_{}, discarded_{};
    struct Task {
        uint draw;
        size_t scratch;
        size_t offset;
        bool dynamic;
        uint job{NoOffset};
        uint vertex{};
        uint copies{1};
        GpuAddress persistent{};
        bool refit{};
    };
    struct SkinSlot {
        Slice blas;
        uint64_t seen{};
        uint phase{};
    };
    // Immutable index section (GPU address and topology) and entity
    // incarnation survive culling, LOD changes and unrelated draw reorders.
    using SkinKey = std::tuple<GpuAddress, uint64_t, uint, uint>;
    std::map<SkinKey, SkinSlot> skins_;
    uint64_t serial_{};
    uint phase_{}, refits_{};
    struct BuildJob {
        uint draw, first, base, lo, hi, window;
    };
    struct Candidate {
        float distance;
        uint index;
        const Instances* instances;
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
    std::vector<std::pair<uint, uint>> sharedPoses_;
    std::vector<BuildJob> motion_, batches_;
    std::vector<Candidate> wind_;
    struct Size {
        size_t output, scratch;
    };
    std::map<std::tuple<uint, uint, bool, uint, bool>, Size> sizes_;
    uint count_{}, skinned_{}, rigid_{}, reused_{}, vertexCount_{}, windProxies_{}, windCopies_{};
    bool unchanged_{};
    Store storage(size_t, bool as);
    void ensure(Store&, size_t, bool as = false);
    Slice allocate(Pool&, size_t);
    void free(Pool&, Slice);
    void planSkin(const Scene&, Task&, size_t);
    void selectWind(const Scene&);
    Size bottomSize(const DrawData&, bool dynamic, uint copies = 1);
    void bottom(const DrawData&, const Task&);
    void fill(const Scene&, GpuAddress, GpuAddress, GpuAddress, GpuAddress);

  public:
    explicit RayScene(Device&);
    struct Preparation {
        struct Piece {
            DrawData item;
            size_t output{}, scratch{};
        };
        std::vector<Piece> pieces;
        size_t scratch{}, charge{};
    };
    Preparation quote(const RawBuffer&, const MeshPacket&, size_t room);
    void prepare(const std::shared_ptr<RawBuffer>&, Preparation&);
    void collect();
    void release(std::span<const GpuAddress> indices);
    bool plan(Scene&);
    GpuAddress build(const Scene&, GpuAddress frame, GpuAddress draws, GpuAddress bones, GpuAddress morphs);
    Json stats() const;
};
} // namespace ifscape::render::dx12
