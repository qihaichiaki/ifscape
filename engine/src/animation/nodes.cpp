#include "document.hpp"
#include <charconv>
#include <stdexcept>

namespace ifscape {
NodeRules3D::NodeRules3D(Values values) {
    for (const auto& [key, visible] : values)
        if (key.empty() || key.find('\0') != std::string::npos)
            throw std::invalid_argument("expected a non-empty glTF node name, #index or *");
    if (!values.empty())
        data_ = std::make_shared<const Values>(std::move(values));
}
NodeRules3D::NodeRules3D(std::initializer_list<Values::value_type> values) : NodeRules3D(Values(values)) {
    if (values.size() != this->values().size())
        throw std::invalid_argument("duplicate glTF node rule");
}
const NodeRules3D::Values& NodeRules3D::values() const {
    static const Values empty;
    return data_ ? *data_ : empty;
}
void NodeRules3D::validate(const std::string& model, const std::string& lodModel) const {
    if (empty())
        return;
    if (model.starts_with("@") || lodModel.starts_with("@"))
        throw std::invalid_argument(model + ": nodes need glTF models");
    if (!lodModel.empty() && lodModel != model)
        for (const auto& [key, visible] : values())
            if (key.starts_with("#"))
                throw std::invalid_argument(model + ": use shared node names across glTF LOD models");
}

namespace animation {
void loadLayout(NodeLayout& layout, const cgltf_data& data) {
    layout.parents.assign(data.nodes_count, -2);
    layout.sceneOrder.reserve(data.nodes_count);
    for (size_t i = 0; i < data.nodes_count; ++i) {
        const auto& node = data.nodes[i];
        if (node.name && *node.name) {
            auto [it, added] = layout.nodeNames.try_emplace(node.name, i);
            if (!added)
                layout.ambiguous[it->second].push_back(i);
        }
        if (!data.scenes_count && !node.parent)
            layout.sceneOrder.push_back(i);
    }
    if (data.scenes_count) {
        const auto& scene = data.scene ? *data.scene : data.scenes[0];
        for (size_t i = 0; i < scene.nodes_count; ++i)
            layout.sceneOrder.push_back(cgltf_node_index(&data, scene.nodes[i]));
    }
    // A parent precedes its children even in a file with reversed indices.
    for (size_t k = 0; k < layout.sceneOrder.size(); ++k) {
        const auto i = layout.sceneOrder[k];
        const auto& node = data.nodes[i];
        if (layout.parents[i] != -2)
            throw std::invalid_argument("duplicate glTF node in default scene");
        layout.parents[i] = node.parent ? int(cgltf_node_index(&data, node.parent)) : -1;
        for (size_t j = 0; j < node.children_count; ++j)
            layout.sceneOrder.push_back(cgltf_node_index(&data, node.children[j]));
    }
}

std::optional<size_t> NodeLayout::findNode(std::string_view key, const std::string& model) const {
    size_t index = 0;
    const auto number = [&] {
        if (key.size() <= 1 || key.front() != '#')
            return false;
        const auto* end = key.data() + key.size();
        const auto result = std::from_chars(key.data() + 1, end, index);
        if (result.ptr == end && result.ec == std::errc::result_out_of_range)
            throw std::invalid_argument(model + ": glTF node index out of range " + std::string(key));
        return result.ec == std::errc() && result.ptr == end;
    };
    if (!number()) {
        const auto found = nodeNames.find(key);
        if (found == nodeNames.end())
            return {};
        index = found->second;
        if (const auto others = ambiguous.find(index); others != ambiguous.end()) {
            auto error = model + ": ambiguous glTF node " + std::string(key) + ". Use #index";
            size_t count = 0;
            const auto candidate = [&](size_t i) {
                if (i < parents.size() && parents[i] != -2)
                    error += std::string(count++ ? ", #" : " (#") + std::to_string(i);
            };
            candidate(index);
            for (const auto i : others->second) {
                if (count == 8) {
                    error += ", ...";
                    break;
                }
                candidate(i);
            }
            throw std::invalid_argument(error + (count ? ")" : ""));
        }
    }
    if (index >= parents.size() || parents[index] == -2)
        throw std::invalid_argument(model + ": node outside the default glTF scene " + std::string(key));
    return index;
}

size_t NodeLayout::resolve(std::string_view key, const std::string& model) const {
    const auto index = findNode(key, model);
    if (!index)
        throw std::invalid_argument(model + ": missing glTF node " + std::string(key));
    return *index;
}

void NodeLayout::select(const NodeRules3D& rules, std::vector<uint8_t>& mask, const std::string& model) const {
    if (rules.empty()) {
        mask.clear();
        return;
    }
    if (parents.empty())
        throw std::invalid_argument(model + ": node rules require a glTF model");
    constexpr uint8_t inherit = 2;
    mask.assign(parents.size(), inherit);
    bool initial = true;
    for (const auto& [key, visible] : rules.values()) {
        if (key == "*") {
            initial = visible;
            continue;
        }
        auto& entry = mask[resolve(key, model)];
        if (entry != inherit)
            throw std::invalid_argument(model + ": multiple visibility rules for glTF node " + key);
        entry = visible;
    }
    for (const auto i : sceneOrder)
        if (mask[i] == inherit)
            mask[i] = parents[i] < 0 ? initial : mask[parents[i]];
}
const NodeLayout& Sockets::layout(Assets& assets, const std::string& file) {
    if (const auto it = rigs_.find(file); it != rigs_.end())
        return it->second;
    if (const auto it = layouts_.find(file); it != layouts_.end())
        return it->second;
    NodeLayout layout;
    loadLayout(layout, *openDocument(assets, file));
    return layouts_.emplace(file, std::move(layout)).first->second;
}
void Sockets::validateNodes(Assets& assets, const Mesh& mesh, const NodeRules3D& rules) {
    if (rules.empty())
        return;
    rules.validate(mesh.model, mesh.lodModel);
    std::vector<uint8_t> mask;
    for (const auto* file : {&mesh.model, &mesh.lodModel})
        if (!file->empty())
            layout(assets, *file).select(rules, mask, *file);
}
} // namespace animation
} // namespace ifscape
