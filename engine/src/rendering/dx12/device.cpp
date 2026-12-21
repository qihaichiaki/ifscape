#include "device.hpp"
#include <d3d12sdklayers.h>
#include <algorithm>
#include <charconv>
#include <cstdio>
#include <stdexcept>

namespace ifscape::render::dx12 {
void check(HRESULT hr, const char* label) {
    if (FAILED(hr)) {
        char hex[16]{};
        std::snprintf(hex, sizeof(hex), "0x%08X", unsigned(hr));
        throw std::runtime_error(std::string("D3D12 ") + label + " failed (" + hex + ")");
    }
}
void Heap::init(ID3D12Device* gpu, D3D12_DESCRIPTOR_HEAP_TYPE type, unsigned count) {
    const D3D12_DESCRIPTOR_HEAP_DESC desc{type, count,
                                          type == D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV
                                              ? D3D12_DESCRIPTOR_HEAP_FLAG_SHADER_VISIBLE
                                              : D3D12_DESCRIPTOR_HEAP_FLAG_NONE,
                                          0};
    check(gpu->CreateDescriptorHeap(&desc, IID_PPV_ARGS(&heap)), "create descriptor heap");
    base = heap->GetCPUDescriptorHandleForHeapStart();
    stride = gpu->GetDescriptorHandleIncrementSize(type);
}
namespace {
struct NoAutomaticAdapter {};
} // namespace
void Device::select(bool automatic) {
    unsigned forced = UINT_MAX;
#ifndef IFSCAPE_RELEASE
    char number[16]{};
    if (const auto len = GetEnvironmentVariableA("IFSCAPE_D3D12_ADAPTER", number, sizeof(number))) {
        const auto end = number + std::min<size_t>(len, sizeof(number));
        const auto [pos, err] = std::from_chars(number, end, forced);
        if (len >= sizeof(number) || pos != end || err != std::errc{} || forced == UINT_MAX)
            throw std::invalid_argument("IFSCAPE_D3D12_ADAPTER expects a non-negative DXGI index");
    }
    char setting[8]{};
    if (GetEnvironmentVariableA("IFSCAPE_D3D12_DEBUG", setting, sizeof(setting)) &&
        (setting[0] == '1' || setting[0] == '2')) {
        ComPtr<ID3D12Debug> debug;
        check(D3D12GetDebugInterface(IID_PPV_ARGS(&debug)), "debug layer (Windows Graphics Tools)");
        debug->EnableDebugLayer();
        if (setting[0] == '2') {
            ComPtr<ID3D12Debug1> gpuDebug;
            check(debug.As(&gpuDebug), "GPU validation interface");
            gpuDebug->SetEnableGPUBasedValidation(true);
        }
        debug_ = true;
    }
#endif
    check(CreateDXGIFactory2(debug_ ? DXGI_CREATE_FACTORY_DEBUG : 0, IID_PPV_ARGS(&factory_)), "DXGI factory");
    bool matched = false;
    for (unsigned i = 0;; ++i) {
        ComPtr<IDXGIAdapter1> card;
        const auto result =
            factory_->EnumAdapterByGpuPreference(i, DXGI_GPU_PREFERENCE_HIGH_PERFORMANCE, IID_PPV_ARGS(&card));
        if (result == DXGI_ERROR_NOT_FOUND)
            break;
        check(result, "enumerate adapters");
        DXGI_ADAPTER_DESC1 info{};
        check(card->GetDesc1(&info), "adapter description");
        if ((forced != UINT_MAX && i != forced) || info.Flags & DXGI_ADAPTER_FLAG_SOFTWARE)
            continue;
        ComPtr<ID3D12Device5> candidate;
        if (FAILED(D3D12CreateDevice(card.Get(), D3D_FEATURE_LEVEL_12_0, IID_PPV_ARGS(&candidate))))
            continue;
        D3D12_FEATURE_DATA_D3D12_OPTIONS support{};
        D3D12_FEATURE_DATA_SHADER_MODEL sm{D3D_SHADER_MODEL_6_6};
        if (FAILED(candidate->CheckFeatureSupport(D3D12_FEATURE_SHADER_MODEL, &sm, sizeof(sm))) ||
            sm.HighestShaderModel < D3D_SHADER_MODEL_6_6 ||
            FAILED(candidate->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS, &support, sizeof(support))) ||
            support.ResourceBindingTier < D3D12_RESOURCE_BINDING_TIER_3)
            continue;
        matched = true;
        D3D12_FEATURE_DATA_D3D12_OPTIONS5 ray{};
        rays = SUCCEEDED(candidate->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS5, &ray, sizeof(ray))) &&
               ray.RaytracingTier >= D3D12_RAYTRACING_TIER_1_1;
        D3D12_FEATURE_DATA_ARCHITECTURE1 architecture{};
        check(candidate->CheckFeatureSupport(D3D12_FEATURE_ARCHITECTURE1, &architecture, sizeof(architecture)),
              "query device memory architecture");
        // Integrated hardware can expose the entire DXR feature set while
        // lacking the throughput for per-pixel visibility and light transport.
        if (automatic && (!rays || architecture.UMA))
            continue;
        gpu = std::move(candidate);
        card.As(&budget_);
        D3D12_FEATURE_DATA_D3D12_OPTIONS7 mesh{};
        const bool meshShader =
            SUCCEEDED(gpu->CheckFeatureSupport(D3D12_FEATURE_D3D12_OPTIONS7, &mesh, sizeof(mesh))) &&
            mesh.MeshShaderTier >= D3D12_MESH_SHADER_TIER_1;
        adapter = utf8(info.Description);
        capabilities = {{"backend", "Direct3D 12"},
                        {"path", "d3d12"},
                        {"requested", automatic ? "auto" : "d3d12"},
                        {"major", 12},
                        {"minor", 0},
                        {"adapter", adapter},
                        {"adapterIndex", i},
                        {"unifiedMemory", architecture.UMA != FALSE},
                        {"dedicatedMiB", info.DedicatedVideoMemory >> 20},
                        {"vendor", info.VendorId},
                        {"compute", true},
                        {"bindingTier", 3},
                        {"shaderTarget", "6.6"},
                        {"meshShader", meshShader},
                        {"rayQuery", rays},
                        {"maxTextureSize", D3D12_REQ_TEXTURE2D_U_OR_V_DIMENSION},
                        {"debugLayer", debug_}};
        return;
    }
    if (forced != UINT_MAX && !matched)
        throw std::runtime_error("IFSCAPE_D3D12_ADAPTER selected a missing or unsupported hardware adapter");
    if (automatic)
        throw NoAutomaticAdapter{};
    throw std::runtime_error("D3D12 requires a hardware adapter with feature level 12_0, Shader Model 6.6 and Resource "
                             "Binding Tier 3. Check the graphics driver and Windows version.");
}
void Device::signature() {
    // Root CBV b0, twenty inline words b1, eight structured SRVs, four
    // UAVs, t8 for layered materials and t9 for water. The refraction
    // shader needs both the surface data and the preceding pose at t7.
    std::array<D3D12_ROOT_PARAMETER, 16> params{};
    for (auto& p : params)
        p.ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_CBV;
    params[0].Descriptor = {0, 0};
    params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[1].Constants = {1, 0, 20};
    for (unsigned i = 0; i < 12; ++i) {
        auto& p = params[i + 2];
        p.ParameterType = i < 8 ? D3D12_ROOT_PARAMETER_TYPE_SRV : D3D12_ROOT_PARAMETER_TYPE_UAV;
        p.Descriptor = {i % 8, 0};
    }
    params[14].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
    params[14].Descriptor = {8, 0};
    params[15].ParameterType = D3D12_ROOT_PARAMETER_TYPE_SRV;
    params[15].Descriptor = {9, 0};
    std::array<D3D12_STATIC_SAMPLER_DESC, 4> samplers{};
    for (unsigned i = 0; i < samplers.size(); ++i) {
        auto& s = samplers[i];
        s.Filter = i == 0   ? D3D12_FILTER_MIN_MAG_MIP_LINEAR
                   : i == 1 ? D3D12_FILTER_MIN_MAG_MIP_POINT
                   : i == 2 ? D3D12_FILTER_ANISOTROPIC
                            : D3D12_FILTER_COMPARISON_MIN_MAG_LINEAR_MIP_POINT;
        s.AddressU = s.AddressV = s.AddressW =
            i == 2 ? D3D12_TEXTURE_ADDRESS_MODE_WRAP : D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
        s.MaxAnisotropy = i == 2 ? 8 : 1;
        s.ComparisonFunc = D3D12_COMPARISON_FUNC_LESS_EQUAL;
        s.BorderColor = D3D12_STATIC_BORDER_COLOR_OPAQUE_WHITE;
        s.MinLOD = 0;
        s.MaxLOD = D3D12_FLOAT32_MAX;
        s.ShaderRegister = i;
        s.ShaderVisibility = D3D12_SHADER_VISIBILITY_ALL;
    }
    D3D12_ROOT_SIGNATURE_DESC desc{UINT(params.size()), params.data(), UINT(samplers.size()), samplers.data(),
                                   D3D12_ROOT_SIGNATURE_FLAG_CBV_SRV_UAV_HEAP_DIRECTLY_INDEXED |
                                       D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
    ComPtr<ID3DBlob> bytes, errors;
    const auto hr = D3D12SerializeRootSignature(&desc, D3D_ROOT_SIGNATURE_VERSION_1, &bytes, &errors);
    if (FAILED(hr) && errors)
        throw std::runtime_error(std::string("D3D12 root signature: ") +
                                 static_cast<const char*>(errors->GetBufferPointer()));
    check(hr, "serialize root signature");
    check(gpu->CreateRootSignature(0, bytes->GetBufferPointer(), bytes->GetBufferSize(), IID_PPV_ARGS(&root)),
          "root signature");
}
Device::Device(HWND hwnd, bool automatic) : hwnd_(hwnd) {
    select(automatic);
    D3D12_COMMAND_QUEUE_DESC desc{};
    desc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    check(gpu->CreateCommandQueue(&desc, IID_PPV_ARGS(&queue_)), "graphics queue");
    check(gpu->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence_)), "queue fence");
    for (auto& frame : frames_)
        check(gpu->CreateCommandAllocator(desc.Type, IID_PPV_ARGS(&frame.allocator)), "frame allocator");
    check(gpu->CreateCommandList1(0, desc.Type, D3D12_COMMAND_LIST_FLAG_NONE, IID_PPV_ARGS(&cmd)), "graphics list");
    views.init(gpu.Get(), D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, descriptors);
    spare_.reserve(descriptors);
    // Slot zero is reserved as the absent-resource sentinel in shader data.
    for (unsigned i = descriptors - 1; i; i--)
        spare_.push_back(i);
    signature();
    check(queue_->GetTimestampFrequency(&frequency_), "timestamp frequency");
    constexpr auto capacity = std::tuple_size_v<decltype(FrameSample::phases)> + 1;
    D3D12_QUERY_HEAP_DESC timer{D3D12_QUERY_HEAP_TYPE_TIMESTAMP, capacity, 0};
    check(gpu->CreateQueryHeap(&timer, IID_PPV_ARGS(&timers_)), "GPU timer");
    ticks_ = buffer(capacity * sizeof(uint64_t), D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_FLAG_NONE,
                    D3D12_HEAP_TYPE_READBACK);
    validate();
    event_ = CreateEventW(nullptr, FALSE, FALSE, nullptr);
    if (!event_)
        throw std::runtime_error("D3D12 cannot create fence event");
}
Device::~Device() {
    cancel();
    try {
        idle();
    } catch (...) {
    }
    for (auto& frame : frames_)
        frame.retired.clear();
    if (frameReady_)
        CloseHandle(frameReady_);
    if (event_)
        CloseHandle(event_);
}
void Device::validate() {
#ifndef IFSCAPE_RELEASE
    if (!debug_)
        return;
    ComPtr<ID3D12InfoQueue> queue;
    check(gpu.As(&queue), "debug message queue");
    std::string errors;
    const auto count = queue->GetNumStoredMessagesAllowedByRetrievalFilter();
    for (UINT64 i = 0; i < count && errors.size() < 3000; ++i) {
        size_t n{};
        if (FAILED(queue->GetMessage(i, nullptr, &n)) || !n)
            continue;
        Bytes data(n);
        auto* item = reinterpret_cast<D3D12_MESSAGE*>(data.data());
        if (FAILED(queue->GetMessage(i, item, &n)) || item->Severity > D3D12_MESSAGE_SEVERITY_WARNING)
            continue;
        // GBV announces its own tracking limitation after ExecuteIndirect
        // changes IB/root bindings. Preserve that notice in diagnostics.
        // Actual incompatible-state messages, even imprecise ones, fail.
        if (item->ID == D3D12_MESSAGE_ID_GPU_BASED_VALIDATION_RESOURCE_STATE_IMPRECISE &&
            item->Severity == D3D12_MESSAGE_SEVERITY_WARNING) {
            capabilities["validationLimit"] = "ExecuteIndirect resource state tracking";
            continue;
        }
        errors += std::to_string(int(item->ID)) + " " + item->pDescription + "\n";
    }
    queue->ClearStoredMessages();
    if (!errors.empty())
        throw std::runtime_error("D3D12 validation:\n" + errors);
#endif
}
unsigned Device::view() {
    if (spare_.empty())
        throw std::runtime_error("D3D12 resource descriptor heap exhausted");
    const auto slot = spare_.back();
    spare_.pop_back();
    return slot;
}
void Device::release(unsigned slot) {
    if (slot)
        spare_.push_back(slot);
}
void Device::bind(bool compute) {
    if (compute)
        cmd->SetComputeRootSignature(root.Get());
    else
        cmd->SetGraphicsRootSignature(root.Get());
}
void Device::viewport(Viewport v) {
    const D3D12_VIEWPORT vp{float(v.x), float(v.y), float(v.width), float(v.height), 0, 1};
    const D3D12_RECT rect{v.x, v.y, v.x + v.width, v.y + v.height};
    cmd->RSSetViewports(1, &vp);
    cmd->RSSetScissorRects(1, &rect);
}
std::unique_ptr<Host> open(void* hwnd, bool automatic) {
    try {
        return std::make_unique<Device>(static_cast<HWND>(hwnd), automatic);
    } catch (const NoAutomaticAdapter&) {
        return {};
    }
}
} // namespace ifscape::render::dx12
