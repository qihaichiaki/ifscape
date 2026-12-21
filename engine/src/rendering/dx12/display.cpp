#include "device.hpp"

namespace ifscape::render::dx12 {
// Scripted captures never need a desktop swap chain. Keeping the scene
// result separate also makes captures reliable after a flip or window resize.
void Device::resize(int w, int h, bool lowLatency) {
    if (swap_ && width_ == w && height_ == h)
        return;
    if (!swap_) {
        DXGI_SWAP_CHAIN_DESC1 desc{};
        desc.Width = w;
        desc.Height = h;
        desc.Format = ldrFormat;
        desc.SampleDesc.Count = 1;
        desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        desc.BufferCount = inFlight;
        desc.Scaling = DXGI_SCALING_STRETCH;
        desc.SwapEffect = DXGI_SWAP_EFFECT_FLIP_DISCARD;
        desc.AlphaMode = DXGI_ALPHA_MODE_IGNORE;
        if (lowLatency)
            desc.Flags = DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT;
        ComPtr<IDXGISwapChain1> chain;
        check(factory_->CreateSwapChainForHwnd(queue_.Get(), hwnd_, &desc, nullptr, nullptr, &chain),
              "create window swap chain");
        check(factory_->MakeWindowAssociation(hwnd_, DXGI_MWA_NO_ALT_ENTER), "disable DXGI Alt+Enter");
        check(chain.As(&swap_), "use DXGI swap chain");
        if (lowLatency) {
            // Keep CPU simulation and GPU raster work overlapped, but never
            // spend a third frame in the queue with stale input.
            check(swap_->SetMaximumFrameLatency(2), "limit queue latency");
            frameReady_ = swap_->GetFrameLatencyWaitableObject();
            if (!frameReady_)
                throw std::runtime_error("DXGI frame latency waitable object unavailable");
            waitForFrame();
        }
        check(gpu->CreateCommandList1(0, D3D12_COMMAND_LIST_TYPE_DIRECT, D3D12_COMMAND_LIST_FLAG_NONE,
                                      IID_PPV_ARGS(&flip_)),
              "presentation list");
        for (auto& slot : back_)
            check(gpu->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&slot.allocator)),
                  "presentation allocator");
    } else {
        idle();
        for (auto& slot : back_)
            slot.color.Reset();
        const UINT flags = frameReady_ ? DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT : 0;
        check(swap_->ResizeBuffers(inFlight, w, h, ldrFormat, flags), "resize window back buffers");
    }
    for (unsigned i = 0; i < inFlight; i++)
        check(swap_->GetBuffer(i, IID_PPV_ARGS(&back_[i].color)), "access window back buffer");
    width_ = w;
    height_ = h;
}
void Device::waitForFrame() {
    // Never block the event pump indefinitely if a window is obscured.
    if (frameReady_ && WaitForSingleObject(frameReady_, 80) == WAIT_FAILED)
        throw std::runtime_error("DXGI frame latency wait failed");
}
void Device::present(bool lowLatency) {
    if (!latest)
        return;
    resize(latest->width, latest->height, lowLatency);
    auto& slot = back_[swap_->GetCurrentBackBufferIndex()];
    waitFor(slot.ready);
    check(slot.allocator->Reset(), "recycle presentation allocator");
    check(flip_->Reset(slot.allocator.Get(), nullptr), "reset presentation list");
    D3D12_RESOURCE_BARRIER transition{};
    transition.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    transition.Transition = {slot.color.Get(), 0, D3D12_RESOURCE_STATE_PRESENT, D3D12_RESOURCE_STATE_COPY_DEST};
    flip_->ResourceBarrier(1, &transition);
    flip_->CopyResource(slot.color.Get(), latest->image.Get());
    std::swap(transition.Transition.StateBefore, transition.Transition.StateAfter);
    flip_->ResourceBarrier(1, &transition);
    check(flip_->Close(), "finish presentation list");
    slot.ready = execute(flip_.Get());
    check(swap_->Present(1, 0), "window presentation");
    validate();
}
} // namespace ifscape::render::dx12
