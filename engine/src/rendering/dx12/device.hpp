#pragma once
#include "host.hpp"
#include "allocation.hpp"
#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>
#include <wrl/client.h>
#include <chrono>
#include <cstring>
#include <memory>
#include <utility>

namespace ifscape::render::dx12 {
using Microsoft::WRL::ComPtr;
using GpuAddress = D3D12_GPU_VIRTUAL_ADDRESS;
using CpuView = D3D12_CPU_DESCRIPTOR_HANDLE;
using Pipeline = ComPtr<ID3D12PipelineState>;
using Clock = std::chrono::steady_clock;
using State = D3D12_RESOURCE_STATES;
constexpr auto ldrFormat = DXGI_FORMAT_R8G8B8A8_UNORM;
constexpr auto hdrFormat = DXGI_FORMAT_R16G16B16A16_FLOAT;
constexpr auto depthFormat = DXGI_FORMAT_D32_FLOAT;
constexpr State shaderRead = D3D12_RESOURCE_STATE_ALL_SHADER_RESOURCE;
constexpr unsigned inFlight = 3;

void check(HRESULT hr, const char* label);
struct Heap {
    void init(ID3D12Device* gpu, D3D12_DESCRIPTOR_HEAP_TYPE type, unsigned count);
    CpuView cpu(unsigned i) const { return {base.ptr + size_t(i) * stride}; }
    ComPtr<ID3D12DescriptorHeap> heap;
    CpuView base{};
    unsigned stride{};
};

struct Upload {
    ID3D12Resource* buffer;
    uint8_t* data;
    uint64_t offset;
    GpuAddress gpu() const { return buffer->GetGPUVirtualAddress() + offset; }
};
class Device;
struct Frame {
    struct Page {
        Resource store;
        uint8_t* ptr;
        size_t capacity, used;
        size_t dynamicBytes{};
    };
    ComPtr<ID3D12CommandAllocator> allocator;
    uint64_t ready{};
    std::vector<Page> pages;
    std::vector<std::shared_ptr<void>> retired;
    size_t bytes{};
    void reset();
    Upload allocate(Device&, size_t size, size_t alignment, bool recurring = false);
};
struct Display {
    Resource image;
    int width{}, height{};
};

class Device final : public Host {
    mutable Allocations allocations_;
    ComPtr<IDXGIAdapter3> budget_;

  public:
    Device(HWND hwnd, bool automatic);
    ~Device() override;
    std::unique_ptr<Graphics> renderer(Assets&) override;
    size_t renderers() const override { return clients; }
    void waitForFrame() override;
    void present(bool lowLatency) override;
    void begin(FrameSample* sample = nullptr);
    void mark(const char* label);
    void submit(bool wait = false);
    void releasePreloadPages();
    void cancel() noexcept;
    void idle();
    void retire(std::shared_ptr<void> asset);
    void pixels(const Display& target, std::span<uint8_t> output);
#ifdef IFSCAPE_DEV
    size_t readbackBytes() const { return readback_ ? size_t(readback_->GetDesc().Width) : 0; }
#endif
    void validate();
    Resource buffer(size_t bytes, State initial, D3D12_RESOURCE_FLAGS flags = D3D12_RESOURCE_FLAG_NONE,
                    D3D12_HEAP_TYPE heap = D3D12_HEAP_TYPE_DEFAULT) const;
    Resource texture(DXGI_FORMAT, int w, int h, State, D3D12_RESOURCE_FLAGS flags = D3D12_RESOURCE_FLAG_NONE,
                     int levels = 1, const D3D12_CLEAR_VALUE* clear = nullptr, int depth = 1, int layers = 1,
                     unsigned samples = 1) const;
    void copyImage(ID3D12Resource*, unsigned level, const uint8_t*, size_t size, unsigned firstRow = 0,
                   unsigned rowCount = 0);
    Upload upload(size_t bytes, size_t alignment = 256) { return active_->allocate(*this, bytes, alignment); }
    void describeMemory(Json&) const;
    template <class T> GpuAddress put(std::span<const T> values, size_t alignment = 16) {
        static_assert(std::is_trivially_copyable_v<T>);
        const auto block = active_->allocate(*this, values.size_bytes(), alignment, true);
        if (!values.empty())
            std::memcpy(block.data, values.data(), values.size_bytes());
        return block.gpu();
    }
    template <class T> GpuAddress put(const std::vector<T>& values) { return put(std::span<const T>(values)); }
    template <class T> GpuAddress constant(const T& value) { return put(std::span<const T>(&value, 1), 256); }
    void barrier(ID3D12Resource* resource, State from, State to,
                 UINT subresource = D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES) const;
    void uav(ID3D12Resource*) const;
    void viewport(Viewport v);
    unsigned view();
    void release(unsigned slot);
    unsigned available() const { return unsigned(spare_.size()); }
    size_t lastUpload() const { return frames_[current_].bytes; }
    uint64_t nextSignal() const { return signal_ + 1; }
    uint64_t cancellations() const { return cancellations_; }
    bool completed(uint64_t fence) const { return fence_->GetCompletedValue() >= fence; }
    void bind(bool compute = false);
    ComPtr<ID3D12Device5> gpu;
    ComPtr<ID3D12GraphicsCommandList4> cmd;
    ComPtr<ID3D12RootSignature> root;
    Heap views;
    Json capabilities;
    std::string adapter;
    bool rays{};
    size_t clients{};
    const Display* latest{};

  private:
    static constexpr unsigned descriptors = 65536;
#ifdef IFSCAPE_DEV
    Resource readback_;
#endif
    std::vector<unsigned> spare_;
    HWND hwnd_;
    ComPtr<IDXGIFactory6> factory_;
    ComPtr<ID3D12CommandQueue> queue_;
    ComPtr<ID3D12Fence> fence_;
    HANDLE event_{};
    uint64_t signal_{};
    uint64_t cancellations_{};
    std::array<Frame, inFlight> frames_;
    Frame* active_{};
    unsigned current_ = inFlight - 1;
    struct Flip {
        ComPtr<ID3D12CommandAllocator> allocator;
        ComPtr<ID3D12Resource> color;
        uint64_t ready{};
    };
    std::array<Flip, inFlight> back_;
    ComPtr<ID3D12GraphicsCommandList> flip_;
    ComPtr<IDXGISwapChain3> swap_;
    HANDLE frameReady_{};
    int width_{}, height_{};
    FrameSample* sample_{};
    Clock::time_point stamp_;
    ComPtr<ID3D12QueryHeap> timers_;
    Resource ticks_;
    uint64_t frequency_{};
    bool debug_{};
    void select(bool automatic);
    void signature();
    void resize(int w, int h, bool lowLatency);
    void waitFor(uint64_t value);
    uint64_t execute(ID3D12CommandList*);
    void timing();
};

// Keep the slot alive as long as any submitted draw can use the resource.
// Owners retire through Device::retire, including temporary mip views.
class View {
    Device* device_;
    unsigned index_;

  public:
    explicit View(Device& d) : device_(&d), index_(d.view()) {}
    ~View() { device_->release(index_); }
    View(const View&) = delete;
    View(View&& o) noexcept : device_(o.device_), index_(std::exchange(o.index_, 0)) {}
    unsigned id() const { return index_; }
    CpuView cpu() const { return device_->views.cpu(index_); }
};

// A recording that throws never reaches the queue. Unsubmitted uploads are
// discarded before the next frame. Candidate creation can fail independently.
class CommandBatch {
    Device* device_;

  public:
    explicit CommandBatch(Device& d, FrameSample* sample = nullptr) : device_(&d) { d.begin(sample); }
    CommandBatch(const CommandBatch&) = delete;
    ~CommandBatch() {
        if (device_)
            device_->cancel();
    }
    void finish(bool wait = false) {
        device_->submit(wait);
        device_ = nullptr;
    }
};
} // namespace ifscape::render::dx12
