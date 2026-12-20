#include "scene.hpp"
#include "rendering/frame_data.hpp"
#include <algorithm>
#include <bit>
#include <cmath>
#include <numeric>
#include <stdexcept>

namespace ifscape::render::dx12 {
namespace {
struct Projector {
    Vec4 x, y, z, tint;
    Vec4 surface, blend;
    uint4 maps;
};
static_assert(sizeof(Projector) == 112);

struct Bounds {
    Vec3 lo, hi;
    void include(const Bounds& b) {
        lo = glm::min(lo, b.lo);
        hi = glm::max(hi, b.hi);
    }
};
Bounds bounds(const Mat4& m) {
    const Vec3 center = m[3];
    const Vec3 extent = (glm::abs(Vec3(m[0])) + glm::abs(Vec3(m[1])) + glm::abs(Vec3(m[2]))) * .5f;
    const Vec3 eps = (glm::abs(center) + extent + 1.f) * 1e-6f;
    return {center - extent - eps, center + extent + eps};
}

// A point visits exactly one leaf. Split a sorted list with stable filtering,
// so every possible receiver (including an offscreen ray hit) sees the same
// order. Crossing boxes duplicate only a 32-bit index, never a projector.
// The global copy budget bounds memory for long strips and coincident boxes.
struct Tree {
    std::vector<Bounds> boxes;
    std::vector<uint4> nodes;
    std::vector<uint> refs;
    uint spare{}, peak{};
    struct Lists {
        std::vector<uint> low, high;
    };
    std::array<Lists, 20> work;
    uint build(const std::vector<uint>& ordered, size_t depth = 0) {
        const uint id = uint(nodes.size()), count = uint(ordered.size());
        nodes.emplace_back();
        if (count > 6 && depth < work.size()) {
            Bounds region = boxes[ordered[0]];
            for (const uint i : ordered)
                region.include(boxes[i]);
            const Vec3 mid = region.lo + (region.hi - region.lo) * .5f;
            uint axis = 3;
            uint cost = count * 2;
            for (uint a = 0; a < 3; ++a) {
                uint left = 0, right = 0;
                for (const uint i : ordered) {
                    left += boxes[i].lo[a] <= mid[a];
                    right += boxes[i].hi[a] >= mid[a];
                }
                const uint extra = left + right - count;
                const uint score = std::max(left, right) * 2 + extra;
                if (score < cost && extra <= spare) {
                    cost = score;
                    axis = a;
                }
            }
            if (axis != 3) {
                auto& [low, high] = work[depth];
                low.clear();
                high.clear();
                for (const uint i : ordered) {
                    if (boxes[i].lo[axis] <= mid[axis])
                        low.push_back(i);
                    if (boxes[i].hi[axis] >= mid[axis])
                        high.push_back(i);
                }
                spare -= uint(low.size() + high.size()) - count;
                const uint left = build(low, depth + 1);
                const uint right = build(high, depth + 1);
                nodes[id] = {axis, std::bit_cast<uint>(mid[axis]), left, right};
                return id;
            }
        }
        nodes[id] = {3, 0, uint(refs.size()), count};
        peak = std::max(peak, count);
        refs.insert(refs.end(), ordered.begin(), ordered.end());
        return id;
    }
};
} // namespace
void Decals::begin() {
    inputs_.clear();
#ifdef IFSCAPE_DEV
    names.clear();
#endif
}

void Decals::add(Images& images, const Decal3D& mark, const Mat4& m, const std::string& id) {
    if (!mark.mask || mark.color.a <= 0 || std::abs(glm::determinant(glm::mat3(m))) < 1e-10f)
        return;
    auto image = [&](const std::string& key) -> uint { return key.empty() ? 0 : images.get(key, true)->id(); };
    inputs_.push_back({m,
                       mark.color,
                       {mark.metallic, mark.roughness, mark.normalScale, mark.emissive},
                       {mark.paint, mark.angle, mark.fade, 0},
                       {image(mark.texture), image(mark.normalMap), image(mark.orm), mark.mask},
                       mark.priority});
#ifdef IFSCAPE_DEV
    names.push_back(id);
#else
    (void)id;
#endif
}
uint4 Decals::upload(Device& d) {
    static_assert(sizeof(Input) == 132 && std::is_trivially_copyable_v<Input>);
    reused_ = false;
    if (inputs_.empty()) {
        if (page_)
            d.retire(std::move(page_));
        nodes_ = references_ = peak_ = 0;
        previous_.clear();
        return layout_ = uint4(0);
    }
    if (inputs_.size() == previous_.size() &&
        std::memcmp(inputs_.data(), previous_.data(), inputs_.size() * sizeof(Input)) == 0) {
        reused_ = true;
        return layout_;
    }
    if (inputs_.size() > 16777216)
        throw std::runtime_error("D3D12 too many active decals");
    const uint count = uint(inputs_.size());
    std::vector<uint> order(count);
    std::iota(order.begin(), order.end(), 0u);
    std::stable_sort(order.begin(), order.end(),
                     [&](uint a, uint b) { return inputs_[a].priority < inputs_[b].priority; });
    Tree tree;
    tree.spare = 3 * count;
    tree.boxes.reserve(count);
    std::vector<Projector> rows;
    rows.reserve(count);
    for (const auto& input : inputs_) {
        const auto inv = glm::transpose(glm::inverse(input.matrix));
        auto blend = input.blend;
        const float angle = blend.y;
        blend.y = glm::cos(glm::radians(angle));
        const float width = glm::cos(glm::radians(std::max(0.f, angle - 10.f))) - blend.y;
        blend.w = angle >= 180 ? 0 : 1.f / std::max(1e-7f, width);
        rows.push_back({inv[0], inv[1], inv[2], Vec4(radiance(Vec3(input.color)), input.color.a), input.surface, blend,
                        input.maps});
        tree.boxes.push_back(bounds(input.matrix));
    }
    Bounds region = tree.boxes[0];
    for (const auto& box : tree.boxes)
        region.include(box);
    const Vec4 header[] = {Vec4(region.lo, 0), Vec4(region.hi, 0)};
    tree.build(order);
    peak_ = tree.peak;
    nodes_ = uint(tree.nodes.size());
    references_ = uint(tree.refs.size());
    const size_t bytes = sizeof(header) + nodes_ * sizeof(uint4) + ((references_ * 4 + 15) & ~size_t(15)) +
                         rows.size() * sizeof(Projector);
    if (!page_ || page_->capacity < bytes || page_->capacity > std::max<size_t>(4096, bytes * 4)) {
        if (page_)
            d.retire(std::move(page_));
        page_ = std::make_shared<RawBuffer>(d, (bytes + 4095) & ~size_t(4095));
    } else {
        d.barrier(page_->data.Get(), shaderRead | D3D12_RESOURCE_STATE_INDEX_BUFFER, D3D12_RESOURCE_STATE_COPY_DEST);
        page_->used = 0;
    }
    page_->append(d, header, sizeof(header));
    page_->append(d, tree.nodes.data(), nodes_ * sizeof(uint4));
    const auto index = page_->append(d, tree.refs.data(), references_ * sizeof(uint));
    const auto data = page_->append(d, rows.data(), count * sizeof(Projector));
    page_->finish(d);
    inputs_.swap(previous_);
    return layout_ = uint4(page_->view.id(), count, index, data);
}
Json Decals::stats() const {
    return {{"active", layout_.y},
            {"nodes", nodes_},
            {"references", references_},
            {"maxCandidates", peak_},
            {"bytes", page_ ? page_->used : 0},
            {"reused", reused_}};
}
} // namespace ifscape::render::dx12
