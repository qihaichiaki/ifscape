#pragma once
#include "device.hpp"

namespace ifscape::render::dx12 {
template <size_t N> constexpr D3D12_SHADER_BYTECODE shader(const unsigned char (&blob)[N]) {
    return {blob, N};
}
enum class Blend { Opaque, Alpha, Multiply, Add, Max, Premultiplied };
enum class Depth { Off, Write, Read, Equal, ReverseWrite, ReverseRead, Overwrite };
struct Pass {
    D3D12_SHADER_BYTECODE vertex, pixel;
    DXGI_FORMAT format{hdrFormat};
    Blend blend{Blend::Opaque};
    Depth depth{Depth::Off};
    D3D12_CULL_MODE cull = D3D12_CULL_MODE_NONE;
    DXGI_FORMAT second = DXGI_FORMAT_UNKNOWN;
    bool maxSecond = false;
    unsigned samples = 1;
    Pipeline build(Device&, std::span<const DXGI_FORMAT> targets = {}) const;
    Pipeline compile(ID3D12Device*, ID3D12RootSignature*, std::span<const DXGI_FORMAT> targets = {}) const;
};
Pipeline compute(Device&, D3D12_SHADER_BYTECODE shader);
} // namespace ifscape::render::dx12
