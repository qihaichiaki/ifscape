#pragma once
#include "rig.hpp"
#include <stdexcept>

namespace ifscape::animation {
struct LimbJoints {
    size_t root, joint;
};

// The two pivots rotate their entire subtrees. Helper bones keep their
// sampled local transforms, even if they share a pivot with a limb bone.
// An animation LOD can omit a limb. An explicitly named missing pivot must
// never fall back to a different parent.
inline std::optional<LimbJoints> findLimb(const Rig& rig, const Hierarchy& tree, const std::string& model, size_t tip,
                                          std::string_view root, std::string_view joint) {
    if (root.empty() && joint.empty()) {
        const auto mid = rig.nodes[tip].parent;
        if (mid < 0 || rig.nodes[mid].parent < 0)
            return std::nullopt;
        return LimbJoints{size_t(rig.nodes[mid].parent), size_t(mid)};
    }
    if (root.empty() || joint.empty())
        return std::nullopt;
    const auto upper = rig.findNode(root, model), bend = rig.findNode(joint, model);
    if (!upper || !bend || !tree.ancestor(*upper, *bend) || !tree.ancestor(*bend, tip))
        return std::nullopt;
    return LimbJoints{*upper, *bend};
}

inline LimbJoints requireLimb(const Rig& rig, const Hierarchy& tree, const std::string& model, size_t tip,
                              const std::string& node, const std::string& root, const std::string& joint) {
    if (const auto limb = findLimb(rig, tree, model, tip, root, joint))
        return *limb;
    if (root.empty() && joint.empty())
        throw std::invalid_argument(model + ": " + node + ": reach needs two ancestors");
    throw std::invalid_argument(model + ": expected distinct reach ancestors root -> joint -> node, got " + root +
                                " -> " + joint + " -> " + node);
}
} // namespace ifscape::animation
