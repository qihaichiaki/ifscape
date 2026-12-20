#pragma once
#include "device.hpp"

namespace ifscape::render::dx12 {
// Off-screen color surfaces enter and leave each pass in shaderRead.
struct ColorSurface {
    Resource image;
    View view;
    Heap rtv;
    int width, height;
    ColorSurface(Device& d, int w, int h, DXGI_FORMAT format = hdrFormat, unsigned samples = 1)
        : view(d), width(w), height(h) {
        D3D12_CLEAR_VALUE black{};
        black.Format = format;
        image = d.texture(format, w, h, shaderRead, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET, 1, &black, 1, 1, samples);
        rtv.init(d.gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1);
        d.gpu->CreateRenderTargetView(image.Get(), nullptr, rtv.cpu(0));
        d.gpu->CreateShaderResourceView(image.Get(), nullptr, view.cpu());
    }
    CpuView write(Device& d) const {
        d.barrier(image.Get(), shaderRead, D3D12_RESOURCE_STATE_RENDER_TARGET);
        return rtv.cpu(0);
    }
    void read(Device& d) const { d.barrier(image.Get(), D3D12_RESOURCE_STATE_RENDER_TARGET, shaderRead); }
};
} // namespace ifscape::render::dx12
