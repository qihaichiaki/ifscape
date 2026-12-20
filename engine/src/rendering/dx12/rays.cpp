#include "rays.hpp"
#include "pipeline.hpp"
#include "DeformCS.dxil.hpp"
#include "DescriptorsCS.dxil.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape::render::dx12 {
namespace {
using Inputs = D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_INPUTS;
using Geometry = D3D12_RAYTRACING_GEOMETRY_DESC;
using Build = D3D12_BUILD_RAYTRACING_ACCELERATION_STRUCTURE_DESC;
constexpr size_t align(size_t bytes, size_t grain = 256) {
    return (bytes + grain - 1) & ~(grain - 1);
}
static_assert(sizeof(D3D12_RAYTRACING_INSTANCE_DESC) == 64);
GpuAddress indexAddress(const DrawData& item) {
    return (uint64_t(item.indexView.y) << 32) | item.indexView.x;
}
GpuAddress blasAddress(const DrawData& item) {
    return (uint64_t(item.trace.y) << 32) | item.trace.x;
}
Geometry triangles(const DrawData& item, bool dynamic, GpuAddress deformed = 0) {
    Geometry shape{};
    shape.Type = D3D12_RAYTRACING_GEOMETRY_TYPE_TRIANGLES;
    auto& mesh = shape.Triangles;
    mesh.IndexBuffer = indexAddress(item);
    mesh.IndexCount = item.geometry.w;
    mesh.IndexFormat = DXGI_FORMAT_R32_UINT;
    mesh.VertexFormat = DXGI_FORMAT_R32G32B32_FLOAT;
    mesh.VertexCount = item.range.z;
    if (dynamic)
        mesh.VertexBuffer = {deformed, 12};
    else
        mesh.VertexBuffer = {mesh.IndexBuffer - item.geometry.z + item.geometry.y, sizeof(MeshVertex)};
    return shape;
}
Inputs bottomInputs(const Geometry& geometry, bool dynamic) {
    Inputs inputs{};
    inputs.Type = D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
    inputs.Flags = dynamic ? D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_BUILD
                           : D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
    inputs.NumDescs = 1;
    inputs.DescsLayout = D3D12_ELEMENTS_LAYOUT_ARRAY;
    inputs.pGeometryDescs = &geometry;
    return inputs;
}
Inputs topInputs(uint count) {
    Inputs inputs{};
    inputs.Type = D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_TOP_LEVEL;
    inputs.Flags = D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
    inputs.NumDescs = count;
    inputs.DescsLayout = D3D12_ELEMENTS_LAYOUT_ARRAY;
    return inputs;
}
void dispatch(Device& d, uint n) {
    if (n)
        d.cmd->Dispatch(std::min(n, 65535u), (n + 65534) / 65535, 1);
}
} // namespace
RayScene::RayScene(Device& d)
    : d_(d), deform_(compute(d, shader(dxil_DeformCS))), descriptors_(compute(d, shader(dxil_DescriptorsCS))) {
}
RayScene::Store RayScene::storage(size_t bytes, bool as) {
    const auto size = align(bytes, 65536);
    const auto state = as ? D3D12_RESOURCE_STATE_RAYTRACING_ACCELERATION_STRUCTURE : D3D12_RESOURCE_STATE_COMMON;
    auto buffer = d_.buffer(size, state, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS);
    return std::make_shared<Storage>(Storage{std::move(buffer), size});
}
void RayScene::ensure(Store& current, size_t size, bool as) {
    if (!size || (current && current->size >= size))
        return;
    auto next = storage(size, as);
    d_.retire(std::move(current));
    current = std::move(next);
}
RayScene::Slice RayScene::allocateStatic(size_t bytes) {
    Slice available;
    auto it = std::find_if(free_.begin(), free_.end(), [bytes](auto& row) { return row.second.bytes >= bytes; });
    if (it == free_.end()) {
        auto page = storage(std::max<size_t>(bytes, 2 * 1024 * 1024), true);
        reserved_ += page->size;
        available = {page, page->address(), page->size};
    } else {
        available = std::move(it->second);
        free_.erase(it);
    }
    if (available.bytes > bytes) {
        const auto next = available.address + bytes;
        free_.emplace(next, Slice{available.storage, next, available.bytes - bytes});
    }
    occupied_ += bytes;
    ++built_;
    return {std::move(available.storage), available.address, bytes};
}
void RayScene::release(std::span<const GpuAddress> indices) {
    // Instance streams can be replaced even when all models survive.
    previous_.clear();
    for (auto key : indices) {
        auto node = cached_.extract(key);
        if (!node)
            continue;
        auto& span = node.mapped();
        occupied_ -= span.bytes;
        ++freed_;
        auto next = free_.lower_bound(span.address);
        if (next != free_.end() && next->second.storage == span.storage && span.address + span.bytes == next->first) {
            span.bytes += next->second.bytes;
            next = free_.erase(next);
        }
        if (next != free_.begin()) {
            auto prev = std::prev(next);
            if (prev->second.storage == span.storage && prev->first + prev->second.bytes == span.address) {
                span.address = prev->first;
                span.bytes += prev->second.bytes;
                free_.erase(prev);
            }
        }
        // The UAV barrier before the next builds orders reuse on the
        // direct queue. A whole page stays alive until its fence completes.
        if (span.bytes == span.storage->size) {
            reserved_ -= span.bytes;
            d_.retire(std::move(span.storage));
        } else {
            const auto address = span.address;
            free_.emplace_hint(next, address, std::move(span));
        }
    }
}
RayScene::Size RayScene::bottomSize(const DrawData& item, bool dynamic) {
    const auto key = std::tuple{item.range.z, item.geometry.w, dynamic};
    if (auto it = sizes_.find(key); it != sizes_.end())
        return it->second;
    const auto shape = triangles(item, dynamic);
    const auto inputs = bottomInputs(shape, dynamic);
    D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO info{};
    d_.gpu->GetRaytracingAccelerationStructurePrebuildInfo(&inputs, &info);
    if (!info.ResultDataMaxSizeInBytes)
        throw std::runtime_error("D3D12 invalid ray geometry");
    const Size size{align(info.ResultDataMaxSizeInBytes), align(info.ScratchDataSizeInBytes)};
    sizes_.emplace(key, size);
    return size;
}
bool RayScene::plan(Scene& scene) {
    count_ = skinned_ = rigid_ = reused_ = vertexCount_ = windProxies_ = 0;
    pending_.clear();
    motion_.clear();
    current_.clear();
    size_t scratch = 0, moving = 0;
    for (uint id = 0; id < scene.opaque; ++id) {
        auto& item = scene.draws[id];
        if (!scene.state.reflected.x && !scene.state.reflected.w && !(item.flags.y & CastShadow))
            continue;
        // Pick one member of a signed LOD crossfade. A second solid caster
        // would shadow the first one, making dissolving foliage go black.
        const auto w = item.detail.y;
        if (w < 0 ? w <= -.5f : w < .5f)
            continue;
        if (item.range.x > 0x01000000u - count_ || id >= 0x01000000u)
            throw std::runtime_error("D3D12 ray scene exceeds the 24-bit instance limit");
        item.trace.z = count_;
        count_ += item.range.x;
        const bool placed = item.flags.w != 0;
        const bool dynamic =
            !placed && (item.flags.z != NoOffset || item.morph.w || item.detail.z > 0 || item.properties.y != 0);
        if (placed && item.properties.y != 0)
            windProxies_ += item.range.x;
        if (dynamic) {
            const auto bytes = bottomSize(item, true);
            item.trace.w = vertexCount_;
            if (item.range.z > 0x08000000u - vertexCount_)
                throw std::runtime_error("D3D12 too many deforming vertices");
            vertexCount_ += item.range.z;
            for (uint first = 0; first < item.range.z; first += 64)
                motion_.push_back({id, first});
            pending_.push_back({id, scratch, moving, true});
            moving += bytes.output;
            scratch += bytes.scratch;
            ++skinned_;
        } else {
            const auto key = indexAddress(item);
            auto [it, created] = cached_.try_emplace(key);
            if (created) {
                const auto bytes = bottomSize(item, false);
                it->second = allocateStatic(bytes.output);
                pending_.push_back({id, scratch, 0, false});
                scratch += bytes.scratch;
                ++rigid_;
            } else
                ++reused_;
            item.trace.x = uint(it->second.address);
            item.trace.y = uint(it->second.address >> 32);
            current_.push_back(
                {item.object,
                 item.node,
                 {item.trace.x, item.trace.y, id, item.flags.y},
                 {item.flags.w, item.range.x, uint(item.properties.x > 0), item.trace.z},
                 item.distances,
                 item.distances.x > 0 || item.distances.y > 0 ? Vec4(Vec3(scene.state.eyeTime), 0) : Vec4(0)});
        }
    }
    unchanged_ = count_ && pending_.empty() && current_ == previous_ && top_;
    if (!count_ || unchanged_)
        return count_ > 0;
    const auto inputs = topInputs(count_);
    D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO info{};
    d_.gpu->GetRaytracingAccelerationStructurePrebuildInfo(&inputs, &info);
    if (!info.ResultDataMaxSizeInBytes)
        throw std::runtime_error("D3D12 invalid top-level ray scene");
    ensure(top_, info.ResultDataMaxSizeInBytes, true);
    ensure(scratch_, std::max<size_t>(scratch, info.ScratchDataSizeInBytes));
    ensure(instances_, size_t(count_) * 64);
    ensure(vertices_, size_t(vertexCount_) * 12);
    ensure(moving_, moving, true);
    for (auto& task : pending_)
        if (task.dynamic) {
            auto& item = scene.draws[task.draw];
            const auto address = moving_->address() + task.offset;
            item.trace.x = uint(address);
            item.trace.y = uint(address >> 32);
        }
    return true;
}
void RayScene::bottom(const DrawData& item, const Task& task) {
    const auto vertex = task.dynamic ? vertices_->address() + size_t(item.trace.w) * 12 : 0;
    const auto shape = triangles(item, task.dynamic, vertex);
    Build build{};
    build.Inputs = bottomInputs(shape, task.dynamic);
    build.DestAccelerationStructureData = blasAddress(item);
    build.ScratchAccelerationStructureData = scratch_->address() + task.scratch;
    d_.cmd->BuildRaytracingAccelerationStructure(&build, 0, nullptr);
}
void RayScene::fill(const Scene& scene, GpuAddress frame, GpuAddress draws, GpuAddress bones, GpuAddress morphs) {
    auto* cmd = d_.cmd.Get();
    cmd->SetComputeRootConstantBufferView(0, frame);
    cmd->SetComputeRootShaderResourceView(2, draws);
    if (vertexCount_) {
        cmd->SetComputeRootShaderResourceView(3, bones);
        cmd->SetComputeRootShaderResourceView(4, morphs);
        cmd->SetComputeRootShaderResourceView(6, d_.put(motion_));
        cmd->SetComputeRootUnorderedAccessView(10, vertices_->address());
        cmd->SetComputeRoot32BitConstant(1, UINT(motion_.size()), 0);
        d_.barrier(vertices_->resource.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
        cmd->SetPipelineState(deform_.Get());
        dispatch(d_, uint(motion_.size()));
        d_.barrier(vertices_->resource.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                   D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
    }
    cmd->SetComputeRootShaderResourceView(6, d_.put(scene.jobs));
    cmd->SetComputeRootUnorderedAccessView(11, instances_->address());
    d_.barrier(instances_->resource.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    cmd->SetPipelineState(descriptors_.Get());
    dispatch(d_, (scene.opaque + 63) / 64 + uint(scene.jobs.size()));
    d_.barrier(instances_->resource.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
               D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE);
}
GpuAddress RayScene::build(const Scene& scene, GpuAddress frame, GpuAddress draws, GpuAddress bones,
                           GpuAddress morphs) {
    if (unchanged_)
        return top_->address();
    fill(scene, frame, draws, bones, morphs);
    d_.mark("rayInstances");
    // BLASes use disjoint scratch ranges. A single barrier makes all of
    // them visible to the TLAS builder and permits scratch reuse there.
    d_.uav(nullptr);
    d_.barrier(scratch_->resource.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    for (const auto& task : pending_)
        bottom(scene.draws[task.draw], task);
    if (!pending_.empty())
        d_.uav(nullptr);
    d_.mark("rayGeometry");
    Build build{};
    build.Inputs = topInputs(count_);
    build.Inputs.InstanceDescs = instances_->address();
    build.DestAccelerationStructureData = top_->address();
    build.ScratchAccelerationStructureData = scratch_->address();
    d_.cmd->BuildRaytracingAccelerationStructure(&build, 0, nullptr);
    d_.uav(top_->resource.Get());
    if (skinned_)
        previous_.clear();
    else
        previous_.swap(current_);
    return top_->address();
}
Json RayScene::stats() const {
    size_t capacity = reserved_;
    for (auto* slot : {&top_, &scratch_, &instances_, &vertices_, &moving_})
        if (*slot)
            capacity += (*slot)->size;
    return {{"instances", count_},
            {"cached", cached_.size()},
            {"staticBuilds", rigid_},
            {"staticBytes", occupied_},
            {"staticCapacity", reserved_},
            {"totalBuilds", built_},
            {"released", freed_},
            {"reused", reused_},
            {"deformedMeshes", skinned_},
            {"deformedVertices", vertexCount_},
            {"tlasReused", unchanged_},
            {"rigidWindInstances", windProxies_},
            {"bytes", capacity}};
}
} // namespace ifscape::render::dx12
