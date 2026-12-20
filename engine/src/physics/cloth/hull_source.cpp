#include "hull_source.hpp"
#include "rendering/mesh_source.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <bit>
#include <stdexcept>

namespace ifscape::cloth {
HullSource::HullSource(Assets& assets, const Mesh& mesh, const Cloth3D& cloth)
    : model_(mesh.model), nodes_(mesh.nodes) {
    animation::Rig rig;
    std::vector<uint8_t> selected;
    std::vector<uint32_t> groups;
    std::map<std::pair<int, size_t>, uint32_t> palette;
    size_t changes = 0;
    uint32_t active = 0;
    render::decodeModel(
        assets, model_, rig,
        [&](render::MeshPart&& part, render::MaterialSource&&, std::span<const render::MeshVertex> input,
            std::span<const uint32_t> indices, std::span<const uint8_t>) {
            if (groups.empty()) {
                rig.select(mesh.nodes, selected, model_);
                groups.resize(rig.nodes.size());
                for (size_t i = 0; i < cloth.hulls.size(); ++i) {
                    const auto& group = cloth.hulls[i];
                    pivots_.push_back(group.front());
                    for (const auto& joint : group)
                        groups.at(rig.resolve(joint, model_)) |= 1u << i;
                }
            }
            if (!selected.empty() && !selected[part.node])
                return;
            const auto* skin = part.skin >= 0 ? &rig.skins[part.skin] : nullptr;
            std::vector<uint32_t> remap(input.size(), UINT32_MAX);
            for (auto row : indices) {
                if (remap[row] != UINT32_MAX)
                    continue;
                // Use the dominant joint, including ties. The sum of two
                // or more smaller influences can also own a region.
                const auto& v = input[row];
                const auto joint = [&](int i) { return skin ? skin->nodes[size_t(v.joints[i])] : size_t(part.node); };
                uint32_t assigned = 0, possible = 0;
                const auto weights = skin ? v.weights : Vec4(1, 0, 0, 0);
                const float largest = std::max({weights.x, weights.y, weights.z, weights.w});
                for (int i = 0; i < 4; ++i)
                    if (weights[i] > 0) {
                        const auto mask = groups[joint(i)];
                        possible |= mask;
                        if (weights[i] >= largest)
                            assigned |= mask;
                    }
                for (uint32_t bits = possible & ~assigned; bits; bits &= bits - 1) {
                    const auto bit = bits & (~bits + 1u);
                    float fraction = 0;
                    for (int i = 0; i < 4; ++i)
                        if (weights[i] > 0 && (groups[joint(i)] & bit))
                            fraction += weights[i];
                    if (fraction >= .5f)
                        assigned |= bit;
                }
                if (!assigned)
                    continue;
                if (vertices_.size() >= 262144)
                    throw std::invalid_argument("cloth hulls exceed 262144 selected vertices");
                active |= assigned;
                remap[row] = uint32_t(vertices_.size());
                auto& dst = vertices_.emplace_back();
                dst.position = v.position;
                dst.groups = assigned;
                dst.weights = weights;
                for (int i = 0; i < 4; ++i)
                    if (weights[i] > 0) {
                        auto node = joint(i);
                        auto [it, add] = palette.emplace(std::pair{part.skin, node}, uint32_t(bones_.size()));
                        if (add)
                            bones_.push_back(
                                {"#" + std::to_string(node), skin ? skin->inverseBind[size_t(v.joints[i])] : Mat4(1)});
                        dst.indices[i] = it->second;
                    }
            }
            if (!part.morph || part.morph->column[0] < 0)
                return;
            for (size_t k = 0; k < part.morph->targets.size(); ++k) {
                Morph morph{"#" + std::to_string(part.node), "#" + std::to_string(k), {}};
                for (auto& channel : part.morph->targets[k].channels)
                    if (channel.field == 0) {
                        for (size_t i = 0; i < channel.delta.size() / 3; ++i) {
                            auto row = remap.at(channel.sparse.empty() ? i : channel.sparse[i]);
                            if (row == UINT32_MAX)
                                continue;
                            const Vec3 dp = glm::make_vec3(channel.delta.data() + 3 * i);
                            if (dp == Vec3(0))
                                continue;
                            if (++changes > 2097152)
                                throw std::invalid_argument("too many hull morph deltas");
                            morph.deltas.push_back({row, dp});
                        }
                    }
                if (!morph.deltas.empty())
                    morphs_.push_back(std::move(morph));
            }
        });
    for (size_t i = 0; i < cloth.hulls.size(); ++i)
        if (!(active & (1u << i)))
            throw std::invalid_argument("cloth hull " + std::to_string(i) + " (" + cloth.hulls[i].front() +
                                        ") has no selected parent vertices");
}

void HullSource::fit(const Context& c, const std::string& parent, Vec3 origin, std::vector<Hull>& result) const {
    const auto local = [&](const std::string& joint) {
        auto m = c.socket(parent, joint);
        m[3] -= Vec4(origin, 0);
        return m;
    };
    std::vector<Mat4> palette;
    palette.reserve(bones_.size());
    for (const auto& entry : bones_)
        palette.push_back(local(entry.joint) * entry.inverse);
    result.resize(pivots_.size());
    std::array<glm::mat3, 16> basis;
    for (size_t i = 0; i < pivots_.size(); ++i) {
        result[i].begin(local(pivots_[i]));
        basis[i] = glm::transpose(glm::mat3_cast(result[i].rotation));
    }
    std::vector<Vec3> offsets;
    for (const auto& target : morphs_) {
        const auto weight = c.morph3D(parent, target.node, target.target);
        if (weight == 0)
            continue;
        if (offsets.empty())
            offsets.resize(vertices_.size(), Vec3(0));
        for (auto& [row, delta] : target.deltas)
            offsets[row] += weight * delta;
    }
    for (size_t i = 0; i < vertices_.size(); ++i) {
        const auto& v = vertices_[i];
        const Vec4 p(offsets.empty() ? v.position : v.position + offsets[i], 1);
        Vec3 point(0);
        for (int k = 0; k < 4; ++k)
            if (v.weights[k] > 0)
                point += v.weights[k] * Vec3(palette[v.indices[k]] * p);
        for (uint32_t bits = v.groups; bits; bits &= bits - 1) {
            auto h = std::countr_zero(bits);
            result[h].add(basis[h] * (point - result[h].pivot));
        }
    }
}
} // namespace ifscape::cloth
