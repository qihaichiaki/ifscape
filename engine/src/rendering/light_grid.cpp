#include "lighting.hpp"
#include "native_device.hpp"
#include <algorithm>

namespace ifscape::render {
#ifndef __EMSCRIPTEN__
namespace {
void upload(const Buffer& buffer, GLuint slot, const void* data, size_t bytes) {
    glBindBuffer(NativeDevice::storage, buffer.id());
    glBufferData(NativeDevice::storage, GLsizeiptr(bytes), data, GL_STREAM_DRAW);
    glBindBufferBase(NativeDevice::storage, slot, buffer.id());
}
} // namespace

// Narrow phase on the GPU. The host produces only a conservative rectangle
// per occupied depth slice. Stable append order is the same as on GL 3.3.
void LightGrid::buildNative(Assets& assets, const Mat4& vp) {
    if (lights_.empty() && occluders_.empty())
        return;
    if (!native_)
        native_.emplace(assets);
    auto& grid = *native_;
    grid.sources.clear();
    for (auto& slab : grid.slabs)
        slab.clear();
    const ClusterView view(vp);
    auto index = [&](Vec4 sphere, const std::array<Vec4, 4>& fields, float cosine, int maxCount, int& count,
                     int& over) {
        int id = -1;
        view.slabs(sphere, Vec3(fields[2]), cosine, [&](const ClusterView::Slab& slab) {
            if (id == -2)
                return;
            if (id < 0) {
                if (count >= maxCount) {
                    ++over;
                    id = -2;
                    return;
                }
                ++count;
                id = int(grid.sources.size() / 6);
                grid.sources.insert(grid.sources.end(), fields.begin(), fields.end());
                grid.sources.emplace_back(slab.center, slab.sine);
                grid.sources.emplace_back(slab.axis, cosine);
            }
            auto& slice = grid.slabs[slab.slice];
            const int first = slab.first.x + columns * slab.first.y;
            const int last = slab.last.x + columns * slab.last.y;
            slice.emplace_back(float(id), float(first), float(last), slab.depth);
            slice.emplace_back(slab.step, slab.limit, slab.reach);
        });
    };
    for (const auto& l : lights_)
        index(l.centerRadius, {l.centerRadius, l.energyCosOuter, l.axisCosInner, l.projection}, l.energyCosOuter.w,
              NativeGrid::lights, count_, overflow_);
    for (const auto& v : occluders_)
        index(v.centerRadius, {v.a, v.b, Vec4(0), Vec4(0)}, -2, NativeGrid::contacts, contacts_, excess_);
    if (grid.sources.empty())
        return;
    // Offsets are integer-valued float indices into the same array. At
    // 3072 sources x 48 slices x 2 float4 records all remain exact.
    auto& spans = grid.upload;
    spans.resize((ClusterView::slices + 4) / 4);
    for (int z = 0; z <= ClusterView::slices; ++z) {
        spans[z / 4][z % 4] = float(spans.size());
        if (z != ClusterView::slices)
            spans.insert(spans.end(), grid.slabs[z].begin(), grid.slabs[z].end());
    }
    const size_t sourceBytes = grid.sources.size() * sizeof(Vec4), spanBytes = spans.size() * sizeof(Vec4);
    upload(grid.records, 0, grid.sources.data(), sourceBytes);
    // Orient the list by slot, then cell. Neighbouring invocations write
    // consecutive words and a 2D game never pays for this allocation.
    const int words = 1 + std::min(count_, int(NativeGrid::perCell)) +
                      (contacts_ ? 1 + std::min(contacts_, int(NativeGrid::perContact)) : 0);
    const size_t required = size_t(words) * clusters * sizeof(GLuint);
    if (grid.allocated < required) {
        glBindBuffer(NativeDevice::storage, grid.cells.id());
        glBufferData(NativeDevice::storage, GLsizeiptr(required), nullptr, GL_DYNAMIC_COPY);
        grid.allocated = required;
    }
    glBindBufferBase(NativeDevice::storage, 1, grid.cells.id());
    upload(grid.spans, 2, spans.data(), spanBytes);
    grid.values = {};
    upload(grid.counters, 3, grid.values.data(), sizeof(grid.values));
    grid.payload = sourceBytes + spanBytes + sizeof(grid.values);
    uploaded_ += grid.payload;
    auto& shader = grid.shader;
    shader.use();
    shader.set("lightCount", count_);
    shader.set("contactCount", contacts_);
    shader.set("orthographic", int(view.orthographic()));
    const auto& native = device();
    native.barrier(NativeDevice::shaderStorageBarrier);
    native.dispatch(1, rows / 2, ClusterView::slices);
    native.barrier(NativeDevice::shaderStorageBarrier | NativeDevice::bufferUpdateBarrier);
    glBindBuffer(NativeDevice::storage, 0);
    grid.pending = true;
    checkGL("native light assignment");
}

std::array<GLuint, 4> LightGrid::NativeGrid::stats() const {
    // Only a requested inspection needs counters back on the CPU.
    if (pending) {
        glBindBuffer(NativeDevice::storage, counters.id());
        glGetBufferSubData(NativeDevice::storage, 0, sizeof(values), values.data());
        glBindBuffer(NativeDevice::storage, 0);
        pending = false;
    }
    return values;
}
#endif

void LightGrid::describe(Json& result) const {
#ifndef __EMSCRIPTEN__
    if (device().compute) {
        const auto counts = native_ && (count_ || contacts_) ? native_->stats() : std::array<GLuint, 4>{};
        result["lightOverflow"] = overflow_ + counts[0];
        result["indirectOverflow"] = excess_ + counts[1];
        result["clusters"] = {{"method", "compute"},
                              {"activeLimit", NativeGrid::lights},
                              {"contactLimit", NativeGrid::contacts},
                              {"lightsPerCell", NativeGrid::perCell},
                              {"contactsPerCell", NativeGrid::perContact},
                              {"peakLights", counts[2]},
                              {"peakContacts", counts[3]},
                              {"droppedSources", overflow_},
                              {"droppedContacts", excess_},
                              {"droppedLightLinks", counts[0]},
                              {"droppedContactLinks", counts[1]},
                              {"cellBytes", native_ ? native_->allocated : 0}};
        return;
    }
#endif
    result["clusters"] = {{"method", "texture"},
                          {"activeLimit", capacity},
                          {"contactLimit", capacity},
                          {"lightsPerCell", perTile},
                          {"contactsPerCell", perTile}};
}
} // namespace ifscape::render
