#include "rays.hpp"
#include "pipeline.hpp"
#include "DeformCS.dxil.hpp"
#include "DescriptorsCS.dxil.hpp"
#include <algorithm>
#include <limits>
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
constexpr size_t staticPage = 2 * 1024 * 1024;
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
bool canRefit(const DrawData& item) {
    return item.flags.z != NoOffset && !item.flags.w;
}
Inputs bottomInputs(std::array<Geometry, 64>& geometries, const DrawData& item, bool dynamic, uint copies,
                    GpuAddress base = 0) {
    for (uint i = 0; i < copies; ++i)
        geometries[i] = triangles(item, dynamic, base + size_t(i) * item.range.z * 12);
    Inputs inputs{};
    inputs.Type = D3D12_RAYTRACING_ACCELERATION_STRUCTURE_TYPE_BOTTOM_LEVEL;
    inputs.Flags = dynamic ? D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_BUILD
                           : D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PREFER_FAST_TRACE;
    if (dynamic && canRefit(item))
        inputs.Flags |= D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_ALLOW_UPDATE;
    inputs.NumDescs = copies;
    inputs.DescsLayout = D3D12_ELEMENTS_LAYOUT_ARRAY;
    inputs.pGeometryDescs = geometries.data();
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
RayScene::Slice RayScene::allocate(Pool& pool, size_t bytes) {
    Slice available;
    auto it =
        std::find_if(pool.free.begin(), pool.free.end(), [bytes](auto& row) { return row.second.bytes >= bytes; });
    if (it == pool.free.end()) {
        // Keep a lone character cheap, then amortize allocations for
        // crowds. Round large skin pages to complete mesh sections.
        auto grain = staticPage;
        if (&pool == &skinPool_) {
            const auto target = std::clamp(pool.reserved / 3, staticPage / 2, 4 * staticPage);
            grain = std::max<size_t>(1, target / bytes) * bytes;
        }
        auto page = storage(std::max(bytes, grain), true);
        pool.reserved += page->size;
        available = {page, page->address(), page->size};
    } else {
        available = std::move(it->second);
        pool.free.erase(it);
    }
    if (available.bytes > bytes) {
        const auto next = available.address + bytes;
        pool.free.emplace(next, Slice{available.storage, next, available.bytes - bytes});
    }
    pool.occupied += bytes;
    return {std::move(available.storage), available.address, bytes};
}
void RayScene::free(Pool& pool, Slice span) {
    pool.occupied -= span.bytes;
    auto next = pool.free.lower_bound(span.address);
    if (next != pool.free.end() && next->second.storage == span.storage && span.address + span.bytes == next->first) {
        span.bytes += next->second.bytes;
        next = pool.free.erase(next);
    }
    if (next != pool.free.begin()) {
        auto prev = std::prev(next);
        if (prev->second.storage == span.storage && prev->first + prev->second.bytes == span.address) {
            span.address = prev->first;
            span.bytes += prev->second.bytes;
            pool.free.erase(prev);
        }
    }
    // The UAV barrier before the next builds orders reuse on the
    // direct queue. A whole page stays alive until its fence completes.
    if (span.bytes == span.storage->size) {
        pool.reserved -= span.bytes;
        d_.retire(std::move(span.storage));
    } else {
        const auto address = span.address;
        pool.free.emplace_hint(next, address, std::move(span));
    }
}
void RayScene::release(std::span<const GpuAddress> indices) {
    // Instance streams can be replaced even when all models survive.
    previous_.clear();
    for (auto key : indices) {
        // Discard all actor slots before the index stream's address
        // can be recycled for different topology.
        auto skin = skins_.lower_bound(SkinKey{key, 0, 0, 0});
        while (skin != skins_.end() && std::get<0>(skin->first) == key) {
            free(skinPool_, std::move(skin->second.blas));
            skin = skins_.erase(skin);
        }
        discarded_ += speculative_.erase(key);
        if (auto node = cached_.extract(key)) {
            free(rigidPool_, std::move(node.mapped()));
            ++freed_;
        }
    }
}
void RayScene::collect() {
    if (speculative_.empty())
        return;
    // Only the transfer, active models and in-flight commands pin a
    // staged page. Cancelled tickets need no scene entity to unload them.
    std::vector<GpuAddress> abandoned;
    for (const auto& [key, source] : speculative_)
        if (source.expired())
            abandoned.push_back(key);
    if (!abandoned.empty())
        release(abandoned);
}
RayScene::Preparation RayScene::quote(const RawBuffer& page, const MeshPacket& src, size_t room) {
    Preparation plan;
    // Admission is conservative: even if every section needs a new
    // destination page and fresh scratch, the stream stays within room.
    // Bound the GPU work of the frame that copies the last geometry stripe.
    uint remaining = 131072;
    for (size_t i = 0; i < src.parts.size() && i < 32; ++i) {
        const auto& part = src.parts[i];
        const auto& range = src.geometry.ranges[i];
        const auto triangles = range.indices / 3;
        if (!triangles || triangles > remaining || part.skin >= 0 || part.morph || part.material.blend)
            continue;
        Section section;
        section.count = int(range.indices);
        section.bind(page, range.vertexStart, range.indexStart, range.vertices);
        DrawData item{};
        item.indexView = section.indexView;
        item.geometry = section.geometry;
        item.range.z = range.vertices;
        const auto bytes = bottomSize(item, false);
        const size_t cost = std::max(staticPage, align(bytes.output, 65536)) + align(bytes.scratch, 65536);
        if (cost > room)
            continue;
        plan.pieces.push_back({item, bytes.output, plan.scratch});
        plan.scratch += bytes.scratch;
        plan.charge += cost;
        room -= cost;
        remaining -= triangles;
    }
    return plan;
}
void RayScene::prepare(const std::shared_ptr<RawBuffer>& page, Preparation& plan) {
    // End of frame, after a possible TLAS build on this same command list.
    // A reused TLAS did not touch scratch. Otherwise the current buffer
    // already is in UAV state until the direct queue submission decays.
    d_.mark("streamGeometry");
    const bool fresh = unchanged_ || !scratch_ || scratch_->size < plan.scratch;
    ensure(scratch_, plan.scratch);
    d_.uav(nullptr);
    if (fresh)
        d_.barrier(scratch_->resource.Get(), D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
    for (auto& piece : plan.pieces) {
        auto& item = piece.item;
        const auto key = indexAddress(item);
        if (cached_.contains(key))
            continue;
        const auto slice = allocate(rigidPool_, piece.output);
        ++built_;
        item.trace.x = uint(slice.address);
        item.trace.y = uint(slice.address >> 32);
        bottom(item, {0, piece.scratch, 0, false});
        cached_.emplace(key, slice);
        speculative_.emplace(key, page);
        ++prefetched_;
    }
    d_.uav(nullptr);
    d_.mark("rayPrefetch");
}
RayScene::Size RayScene::bottomSize(const DrawData& item, bool dynamic, uint copies) {
    const auto key = std::tuple{item.range.z, item.geometry.w, dynamic, copies, dynamic && canRefit(item)};
    if (auto it = sizes_.find(key); it != sizes_.end())
        return it->second;
    std::array<Geometry, 64> shapes;
    const auto inputs = bottomInputs(shapes, item, dynamic, copies);
    D3D12_RAYTRACING_ACCELERATION_STRUCTURE_PREBUILD_INFO info{};
    d_.gpu->GetRaytracingAccelerationStructurePrebuildInfo(&inputs, &info);
    if (!info.ResultDataMaxSizeInBytes)
        throw std::runtime_error("D3D12 invalid ray geometry");
    const Size size{align(info.ResultDataMaxSizeInBytes),
                    align(std::max(info.ScratchDataSizeInBytes, info.UpdateScratchDataSizeInBytes))};
    sizes_.emplace(key, size);
    return size;
}
void RayScene::selectWind(const Scene& scene) {
    wind_.clear();
    batches_.assign(scene.jobs.size(), BuildJob{0, 0, NoOffset, 0, 0, 0});
    if (scene.wind.empty())
        return;
    const Vec3 eye(scene.state.eyeTime);
    for (const auto& stream : scene.wind) {
        const auto& item = scene.draws[stream.draw];
        if (!scene.state.reflected.x && !scene.state.reflected.w && !(item.flags.y & CastShadow))
            continue;
        const auto& m = item.object;
        const auto band = item.distances;
        const Vec3 x = glm::abs(Vec3(m[0])), y = glm::abs(Vec3(m[1])), z = glm::abs(Vec3(m[2]));
        for (uint i = 0; i < stream.instances->blocks.size(); ++i) {
            const auto& block = stream.instances->blocks[i];
            const float dist = glm::distance(eye, Vec3(m * Vec4(block.center, 1)));
            const float radius = glm::length(x * block.half.x + y * block.half.y + z * block.half.z);
            if (dist + radius < band.x - band.z * .5f || (band.y > 0 && dist - radius >= band.y - band.w * .5f))
                continue;
            wind_.push_back({dist - radius, item.range.w + i, stream.instances});
        }
    }
    std::sort(wind_.begin(), wind_.end(), [](const auto& a, const auto& b) {
        return a.distance == b.distance ? a.index < b.index : a.distance < b.distance;
    });
    // Bound both BLAS build cost and scratch memory. Far groups outside
    // this budget retain shared rigid shadows and reflections.
    uint vertices = 524288, triangles = 393216, copies = 8192;
    for (const auto& candidate : wind_) {
        const auto& job = scene.jobs[candidate.index];
        const auto& item = scene.draws[job.drawId];
        const uint total = std::min(64u, item.range.x - job.first);
        const uint n = std::min({total, copies, vertices / item.range.z, triangles / (item.geometry.w / 3)});
        if (!n)
            continue;
        // A dense tree can exhaust the budget before a full group fits.
        // Choose the closest contiguous window so GeometryIndex can still
        // address each original placement without an extra GPU lookup.
        uint begin = 0;
        if (n < total) {
            const auto& source = *candidate.instances;
            const auto& bounds = source.blocks[job.first / 64];
            std::array<double, 64> costs;
            double score = 0, best = std::numeric_limits<double>::max();
            for (uint i = 0; i < total; ++i) {
                const auto& u = source.pivots[job.first + i];
                const auto local = bounds.center + bounds.half * (Vec3(u[0], u[1], u[2]) * (2.f / 255.f) - 1.f);
                const auto d = glm::distance(eye, Vec3(item.object * Vec4(local, 1)));
                const auto band = item.distances;
                const bool outside = d < band.x - band.z * .5f || (band.y > 0 && d >= band.y - band.w * .5f);
                costs[i] = outside ? 1e9 : d;
                score += costs[i];
                if (i >= n)
                    score -= costs[i - n];
                if (i + 1 >= n && score < best) {
                    best = score;
                    begin = i + 1 - n;
                }
            }
        }
        batches_[candidate.index].window = (begin << 8) | n;
        copies -= n;
        vertices -= n * item.range.z;
        triangles -= n * (item.geometry.w / 3);
        if (!copies || !vertices || !triangles)
            break;
    }
}
void RayScene::planSkin(const Scene& scene, Task& task, size_t bytes) {
    const auto& item = scene.draws[task.draw];
    const auto owner = scene.owners[task.draw];
    if (!owner || !canRefit(item))
        return;
    const SkinKey key{indexAddress(item), owner, item.range.z, item.geometry.w};
    auto [it, added] = skins_.try_emplace(key);
    auto& slot = it->second;
    if (added) {
        slot.blas = allocate(skinPool_, bytes);
        slot.phase = phase_++;
    } else if (slot.seen == serial_) {
        // Multiple uses of the same primitive on a single model may
        // have different poses. Keep their destinations disjoint.
        return;
    } else if ((serial_ + slot.phase) % 16 != 0) {
        // Periodically repartition even if the topology is unchanged.
        // Distribute full builds across frames in a crowd.
        task.refit = true;
        ++refits_;
    }
    task.persistent = slot.blas.address;
    slot.seen = serial_;
}
bool RayScene::plan(Scene& scene) {
    ++serial_;
    // Gathering can discard a staging ticket. Reclaim its old address
    // before a newly allocated page can match it, including offline probes.
    collect();
    count_ = skinned_ = rigid_ = reused_ = vertexCount_ = windProxies_ = windCopies_ = refits_ = 0;
    pending_.clear();
    sharedPoses_.clear();
    std::map<std::pair<GpuAddress, uint>, uint> posed;
    motion_.clear();
    current_.clear();
    selectWind(scene);
    size_t scratch = 0, moving = 0;
    const auto deform = [&](uint id, uint copies, uint first, uint job) {
        const auto& item = scene.draws[id];
        const auto bytes = bottomSize(item, true, copies);
        if (item.range.z > (0x08000000u - vertexCount_) / copies)
            throw std::runtime_error("D3D12 too many deforming vertices");
        const auto total = item.range.z * copies;
        for (uint start = 0; start < total; start += 64)
            motion_.push_back({id, first, vertexCount_, start, total, 0});
        pending_.push_back({id, scratch, moving, true, job, vertexCount_, copies});
        planSkin(scene, pending_.back(), bytes.output);
        if (!pending_.back().persistent)
            moving += bytes.output;
        scratch += bytes.scratch;
        vertexCount_ += total;
        ++skinned_;
    };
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
        const bool placed = item.flags.w != 0;
        if (placed) {
            uint rigid = 0;
            for (uint first = 0; first < item.range.x; first += 64) {
                const uint index = item.range.w + first / 64;
                const uint n = std::min(64u, item.range.x - first);
                auto& job = batches_[index];
                job.draw = id;
                job.first = first;
                job.base = count_;
                const auto selected = job.window & 255u;
                if (selected) {
                    deform(id, selected, first + (job.window >> 8), index);
                    ++count_;
                    windCopies_ += selected;
                }
                rigid += n - selected;
                count_ += n - selected;
            }
            if (item.properties.y != 0)
                windProxies_ += rigid;
            if (!rigid)
                continue;
        } else
            ++count_;
        const bool dynamic =
            !placed && (item.flags.z != NoOffset || item.morph.w || item.detail.z > 0 || item.properties.y != 0);
        if (dynamic) {
            // Disjoint draw IDs, textures and world matrices can all use
            // one BLAS built from identical object-space skinning. Sway
            // depends on world position and cannot use this sharing path.
            if (item.flags.z != NoOffset && item.properties.y == 0 && !item.morph.w && item.detail.z == 0) {
                auto [source, unique] = posed.try_emplace(std::pair{indexAddress(item), item.flags.z}, id);
                if (!unique) {
                    auto& original = scene.draws[source->second];
                    original.flags.y |= PoseTrace;
                    item.flags.y |= PoseTrace;
                    item.trace.w = original.trace.w;
                    sharedPoses_.emplace_back(id, source->second);
                    continue;
                }
            }
            item.trace.w = vertexCount_;
            deform(id, 1, 0, NoOffset);
        } else {
            const auto key = indexAddress(item);
            auto [it, created] = cached_.try_emplace(key);
            if (created) {
                const auto bytes = bottomSize(item, false);
                it->second = allocate(rigidPool_, bytes.output);
                ++built_;
                pending_.push_back({id, scratch, 0, false});
                scratch += bytes.scratch;
                ++rigid_;
            } else {
                if (!speculative_.empty())
                    hits_ += speculative_.erase(key);
                ++reused_;
            }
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
    for (auto it = skins_.begin(); it != skins_.end();) {
        if (it->second.seen == serial_)
            ++it;
        else {
            free(skinPool_, std::move(it->second.blas));
            it = skins_.erase(it);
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
            const auto address = task.persistent ? task.persistent : moving_->address() + task.offset;
            if (task.job != NoOffset) {
                auto& job = batches_[task.job];
                job.lo = uint(address);
                job.hi = uint(address >> 32);
                continue;
            }
            item.trace.x = uint(address);
            item.trace.y = uint(address >> 32);
        }
    for (auto [id, source] : sharedPoses_) {
        scene.draws[id].trace.x = scene.draws[source].trace.x;
        scene.draws[id].trace.y = scene.draws[source].trace.y;
    }
    return true;
}
void RayScene::bottom(const DrawData& item, const Task& task) {
    const auto vertex = task.dynamic ? vertices_->address() + size_t(task.vertex) * 12 : 0;
    std::array<Geometry, 64> shapes;
    Build build{};
    build.Inputs = bottomInputs(shapes, item, task.dynamic, task.copies, vertex);
    build.DestAccelerationStructureData = task.job == NoOffset ? blasAddress(item) : moving_->address() + task.offset;
    if (task.refit) {
        build.Inputs.Flags |= D3D12_RAYTRACING_ACCELERATION_STRUCTURE_BUILD_FLAG_PERFORM_UPDATE;
        build.SourceAccelerationStructureData = build.DestAccelerationStructureData;
    }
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
    cmd->SetComputeRootShaderResourceView(6, d_.put(batches_));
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
    size_t capacity = rigidPool_.reserved + skinPool_.reserved;
    for (auto* slot : {&top_, &scratch_, &instances_, &vertices_, &moving_})
        if (*slot)
            capacity += (*slot)->size;
    return {{"instances", count_},
            {"cached", cached_.size()},
            {"staticBuilds", rigid_},
            {"staticBytes", rigidPool_.occupied},
            {"staticCapacity", rigidPool_.reserved},
            {"skinBytes", skinPool_.occupied},
            {"skinCapacity", skinPool_.reserved},
            {"totalBuilds", built_},
            {"prefetched", prefetched_},
            {"prefetchHits", hits_},
            {"prefetchPending", speculative_.size()},
            {"prefetchDiscarded", discarded_},
            {"released", freed_},
            {"reused", reused_},
            {"deformedMeshes", skinned_},
            {"refits", refits_},
            {"sharedPoses", sharedPoses_.size()},
            {"deformedVertices", vertexCount_},
            {"tlasReused", unchanged_},
            {"rigidWindInstances", windProxies_},
            {"deformedWindInstances", windCopies_},
            {"bytes", capacity}};
}
} // namespace ifscape::render::dx12
