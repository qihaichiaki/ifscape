#include "device.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape::render::dx12 {
namespace {
constexpr size_t pageBytes = 2 * 1024 * 1024;
constexpr size_t alignUp(size_t n, size_t alignment) {
    return (n + alignment - 1) & ~(alignment - 1);
}
double elapsed(Clock::time_point then, Clock::time_point now = Clock::now()) {
    return std::chrono::duration<double, std::milli>(now - then).count();
}
} // namespace
FrameSample::Memory Allocations::snapshot() const {
    FrameSample::Memory result;
    const auto bytes = [this](Pool pool) { return groups[size_t(pool)].bytes; };
    result.current = current;
    result.peak = peak;
    result.targets = bytes(Pool::Targets);
    result.textures = bytes(Pool::Textures);
    result.buffers = bytes(Pool::Buffers);
    result.acceleration = bytes(Pool::Acceleration);
    result.upload = bytes(Pool::Upload);
    result.readback = bytes(Pool::Readback);
    for (size_t i = 0; i < size_t(Pool::Upload); ++i)
        result.objects += groups[i].count;
    return result;
}
void Device::describeMemory(Json& out) const {
    const auto m = allocations_.snapshot();
    size_t retired = 0;
    for (const auto& f : frames_)
        retired += f.retired.size();
    out["objects"] = m.objects;
    out["memory"] = {{"defaultBytes", m.current}, {"peakBytes", m.peak},    {"buffers", m.buffers},
                     {"textures", m.textures},    {"targets", m.targets},   {"acceleration", m.acceleration},
                     {"upload", m.upload},        {"readback", m.readback}, {"pendingReleases", retired}};
}
Resource Device::buffer(size_t size, State state, D3D12_RESOURCE_FLAGS flags, D3D12_HEAP_TYPE type) const {
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = type;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = std::max<size_t>(size, 16);
    desc.Height = desc.DepthOrArraySize = desc.MipLevels = desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    desc.Flags = flags;
    ComPtr<ID3D12Resource> result;
    check(gpu->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state, nullptr, IID_PPV_ARGS(&result)),
          "allocate buffer");
    const auto pool = type == D3D12_HEAP_TYPE_UPLOAD                                    ? Pool::Upload
                      : type == D3D12_HEAP_TYPE_READBACK                                ? Pool::Readback
                      : state == D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE ? Pool::Acceleration
                                                                                        : Pool::Buffers;
    const auto info = gpu->GetResourceAllocationInfo(0, 1, &desc);
    return Resource(result.Detach(), allocations_, pool, info.SizeInBytes);
}
Resource Device::texture(DXGI_FORMAT format, int w, int h, State state, D3D12_RESOURCE_FLAGS flags, int levels,
                         const D3D12_CLEAR_VALUE* clear, int depth, int layers, unsigned samples) const {
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = depth > 1 ? D3D12_RESOURCE_DIMENSION_TEXTURE3D : D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    desc.Width = w;
    desc.Height = h;
    desc.DepthOrArraySize = UINT16(depth > 1 ? depth : layers);
    desc.MipLevels = UINT16(levels);
    desc.Format = format;
    desc.SampleDesc.Count = samples;
    desc.Flags = flags;
    ComPtr<ID3D12Resource> result;
    check(gpu->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state, clear, IID_PPV_ARGS(&result)),
          "allocate texture");
    const auto pool = flags & (D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET | D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL)
                          ? Pool::Targets
                          : Pool::Textures;
    const auto info = gpu->GetResourceAllocationInfo(0, 1, &desc);
    return Resource(result.Detach(), allocations_, pool, info.SizeInBytes);
}
void Device::copyImage(ID3D12Resource* image, unsigned level, const uint8_t* bytes, size_t size, unsigned firstRow,
                       unsigned rowCount) {
    const auto desc = image->GetDesc();
    if (level >= unsigned(desc.MipLevels) * desc.DepthOrArraySize)
        throw std::runtime_error("D3D12 invalid image subresource");
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT layout{};
    UINT64 total{}, rowSize{};
    UINT rows{};
    gpu->GetCopyableFootprints(&desc, level, 1, 0, &layout, &rows, &rowSize, &total);
    if (rowCount || firstRow) {
        // CopyTextureRegion addresses texels. The placed footprint has
        // one row per BC block and a pitch aligned to the device layout.
        const UINT block = desc.Format == DXGI_FORMAT_BC7_UNORM ? 4 : 1;
        const UINT height = std::max(1u, desc.Height >> (level % desc.MipLevels));
        if (desc.Dimension != D3D12_RESOURCE_DIMENSION_TEXTURE2D || !rowCount || firstRow >= height ||
            rowCount > height - firstRow || firstRow % block || (rowCount % block && firstRow + rowCount != height))
            throw std::runtime_error("D3D12 invalid image row range");
        rows = (rowCount + block - 1) / block;
        layout.Footprint.Height = rows * block;
        total = size_t(rows - 1) * layout.Footprint.RowPitch + rowSize;
    }
    if (rowSize * rows * layout.Footprint.Depth != size || !size)
        throw std::runtime_error("D3D12 invalid image payload size");
    auto block = upload(total, D3D12_TEXTURE_DATA_PLACEMENT_ALIGNMENT);
    for (size_t y = 0; y < rows * layout.Footprint.Depth; ++y)
        std::memcpy(block.data + y * layout.Footprint.RowPitch, bytes + y * rowSize, rowSize);
    D3D12_TEXTURE_COPY_LOCATION src{}, dst{};
    src.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    src.pResource = block.buffer;
    src.PlacedFootprint = layout;
    src.PlacedFootprint.Offset = block.offset;
    dst.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    dst.pResource = image;
    dst.SubresourceIndex = level;
    cmd->CopyTextureRegion(&dst, 0, firstRow, 0, &src, nullptr);
}
void Frame::reset() {
    retired.clear();
    // A stream of animated vertices or draws may fill more than one page.
    // Keep a busy oversized page through fence rotation, never a one-off
    // texture transfer or a page now used just for small uniforms.
    std::erase_if(pages,
                  [](const Page& p) { return !p.used || (p.capacity > pageBytes && p.dynamicBytes < p.capacity / 2); });
    for (auto& page : pages)
        page.used = page.dynamicBytes = 0;
    bytes = 0;
}
Upload Frame::allocate(Device& d, size_t n, size_t alignment, bool recurring) {
    bytes += n;
    n = std::max<size_t>(16, n);
    for (auto& page : pages) {
        const auto offset = alignUp(page.used, alignment);
        if (offset + n > page.capacity)
            continue;
        page.used = offset + n;
        if (recurring)
            page.dynamicBytes += n;
        return {page.store.Get(), page.ptr + offset, offset};
    }
    const auto capacity = std::max(pageBytes, alignUp(n, 65536));
    auto store =
        d.buffer(capacity, D3D12_RESOURCE_STATE_GENERIC_READ, D3D12_RESOURCE_FLAG_NONE, D3D12_HEAP_TYPE_UPLOAD);
    const D3D12_RANGE empty{};
    void* ptr{};
    check(store->Map(0, &empty, &ptr), "map upload arena");
    auto& page = pages.emplace_back(Page{std::move(store), static_cast<uint8_t*>(ptr), capacity, n, recurring ? n : 0});
    return {page.store.Get(), page.ptr, 0};
}
void Device::waitFor(uint64_t value) {
    const auto done = fence_->GetCompletedValue();
    if (done == UINT64_MAX)
        check(gpu->GetDeviceRemovedReason(), "device removed");
    if (done >= value)
        return;
    check(fence_->SetEventOnCompletion(value, event_), "arm queue fence");
    if (WaitForSingleObject(event_, 30000) != WAIT_OBJECT_0) {
        check(gpu->GetDeviceRemovedReason(), "device removed");
        throw std::runtime_error("D3D12 queue timeout");
    }
    if (fence_->GetCompletedValue() == UINT64_MAX)
        check(gpu->GetDeviceRemovedReason(), "device removed");
}
void Device::idle() {
    waitFor(signal_);
    for (auto& frame : frames_)
        frame.retired.clear();
}
uint64_t Device::execute(ID3D12CommandList* list) {
    queue_->ExecuteCommandLists(1, &list);
    check(queue_->Signal(fence_.Get(), signal_ + 1), "signal queue fence");
    return ++signal_;
}
void Device::retire(std::shared_ptr<void> resource) {
    if (!resource)
        return;
    auto& frame = frames_[current_];
    frame.ready = std::max(frame.ready, signal_);
    frame.retired.emplace_back(std::move(resource));
}
void Device::begin(FrameSample* sample) {
    if (active_)
        throw std::logic_error("D3D12 nested recording");
    current_ = (current_ + 1) % inFlight;
    auto& frame = frames_[current_];
    waitFor(frame.ready);
    frame.reset();
    check(frame.allocator->Reset(), "reset allocator");
    check(cmd->Reset(frame.allocator.Get(), nullptr), "record graphics commands");
    active_ = &frame;
    ID3D12DescriptorHeap* heap = views.heap.Get();
    cmd->SetDescriptorHeaps(1, &heap);
    bind();
    bind(true);
    cmd->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    sample_ = sample;
    if (sample_) {
        *sample_ = {};
        stamp_ = Clock::now();
        cmd->EndQuery(timers_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, 0);
    }
}
void Device::mark(const char* label) {
    if (!sample_ || sample_->count == sample_->phases.size())
        return;
    const auto now = Clock::now();
    sample_->phases[sample_->count++] = {label, elapsed(stamp_, now), 0};
    stamp_ = now;
    cmd->EndQuery(timers_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, UINT(sample_->count));
}
void Device::timing() {
    if (!sample_)
        return;
    const auto start = Clock::now();
    D3D12_RANGE range{0, sizeof(uint64_t) * (sample_->count + 1)}, empty{};
    void* ptr{};
    check(ticks_->Map(0, &range, &ptr), "read GPU timestamps");
    const auto* data = static_cast<const uint64_t*>(ptr);
    sample_->gpuValid = true;
    sample_->timestampBits = 64;
    for (size_t i = 0; i < sample_->count; ++i) {
        if (data[i + 1] < data[i])
            sample_->gpuValid = false;
        else
            sample_->phases[i].gpuMs = double(data[i + 1] - data[i]) * 1000. / frequency_;
    }
    ticks_->Unmap(0, &empty);
    sample_->memory = allocations_.snapshot();
    DXGI_QUERY_VIDEO_MEMORY_INFO info{};
    if (budget_ && SUCCEEDED(budget_->QueryVideoMemoryInfo(0, DXGI_MEMORY_SEGMENT_GROUP_LOCAL, &info))) {
        sample_->memory.budget = info.Budget;
        sample_->memory.localUsage = info.CurrentUsage;
    }
    sample_->readbackMs = elapsed(start);
    sample_ = nullptr;
}
void Device::submit(bool wait) {
    if (sample_)
        cmd->ResolveQueryData(timers_.Get(), D3D12_QUERY_TYPE_TIMESTAMP, 0, UINT(sample_->count + 1), ticks_.Get(), 0);
    auto* frame = std::exchange(active_, nullptr);
    check(cmd->Close(), "close graphics list");
    validate();
    frame->ready = execute(cmd.Get());
    if (wait || sample_ || debug_) {
        const auto start = Clock::now();
        waitFor(frame->ready);
        if (sample_)
            sample_->waitMs = elapsed(start);
        timing();
    }
    validate();
}
void Device::releasePreloadPages() {
    // A large preload can occupy hundreds of MiB of mapped upload heaps.
    // Free them before play, not on the first rotation through the frame
    // ring. Ordinary draw and stream submissions remain asynchronous.
    auto& frame = frames_[current_];
    if (frame.bytes <= pageBytes)
        return;
    waitFor(frame.ready);
    frame.pages.clear();
}
void Device::cancel() noexcept {
    ++cancellations_;
    if (active_)
        cmd->Close();
    active_ = nullptr;
    sample_ = nullptr;
}
void Device::barrier(ID3D12Resource* resource, State from, State to, UINT subresource) const {
    if (from == to)
        return;
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition = {resource, subresource, from, to};
    cmd->ResourceBarrier(1, &barrier);
}
void Device::uav(ID3D12Resource* resource) const {
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
    barrier.UAV.pResource = resource;
    cmd->ResourceBarrier(1, &barrier);
}
void Device::pixels(const Display& target, std::span<uint8_t> output) {
    if (!target.image)
        throw std::runtime_error("D3D12 capture before the first frame");
    const size_t row = size_t(target.width) * 4;
    if (output.size() != row * target.height)
        throw std::runtime_error("D3D12 readback size mismatch");
    const auto desc = target.image->GetDesc();
    D3D12_PLACED_SUBRESOURCE_FOOTPRINT layout{};
    UINT64 size{};
    gpu->GetCopyableFootprints(&desc, 0, 1, 0, &layout, nullptr, nullptr, &size);
    const auto allocate = [&] {
        return buffer(size, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_FLAG_NONE, D3D12_HEAP_TYPE_READBACK);
    };
    Resource temporary;
    ID3D12Resource* staging{};
#ifdef IFSCAPE_DEV
    // A preview is synchronous. The previous transfer has finished and
    // unmapped before the next camera gesture can reuse this allocation.
    if (size <= 64u * 1024 * 1024) {
        if (readbackBytes() < size)
            readback_ = allocate();
        staging = readback_.Get();
    }
#endif
    if (!staging) {
        temporary = allocate();
        staging = temporary.Get();
    }
    CommandBatch capture(*this);
    D3D12_TEXTURE_COPY_LOCATION src{}, dst{};
    src.pResource = target.image.Get();
    src.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    dst.pResource = staging;
    dst.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    dst.PlacedFootprint = layout;
    cmd->CopyTextureRegion(&dst, 0, 0, 0, &src, nullptr);
    capture.finish(true);
    D3D12_RANGE read{0, size}, empty{};
    void* ptr{};
    check(staging->Map(0, &read, &ptr), "map screenshot");
    for (int y = 0; y < target.height; ++y)
        std::memcpy(output.data() + y * row, static_cast<uint8_t*>(ptr) + size_t(y) * layout.Footprint.RowPitch, row);
    staging->Unmap(0, &empty);
}
} // namespace ifscape::render::dx12
