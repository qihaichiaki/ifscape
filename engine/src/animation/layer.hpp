#pragma once

#include "rig.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape::animation::layers {
// glTF does not require a parent to come before its children. Propagate
// membership once per node without building an adjacency list per actor.
struct Mask {
    using Branch = uint8_t;
    static constexpr Branch Unknown = 0, Outside = 1, Inside = 2, Excluded = 3;
    std::vector<Branch>& branches;
    size_t root;
    Mask(const Rig& rig, const Hierarchy& tree, const AnimationLayer3D& layer, const std::string& file,
         std::vector<Branch>& scratch)
        : branches(scratch), root(rig.nodes.size()) {
        branches.assign(root, Unknown);
        layer.validate();
        const auto find=[&](const std::string& name) {
            auto found=rig.nodeNames.find(name);
            if (found==rig.nodeNames.end()) throw std::invalid_argument(file+": missing animation node "+name);
            return found->second;
        };
        if (!layer.root.empty()) {
            root=find(layer.root);
            branches.at(root)=Inside;
        }
        for (const auto& name:layer.exclude) {
            auto& branch=branches.at(find(name));
            if (branch!=Unknown) throw std::invalid_argument(file+": duplicated animation branch "+name);
            branch=Excluded;
        }
        for (const auto i:tree.order) {
            const auto parent=rig.nodes[i].parent;
            const auto inherited=parent<0?(layer.root.empty()?Inside:Outside):branches[parent];
            if (branches[i]==Unknown) branches[i]=inherited;
            else if (branches[i]==Excluded && inherited==Outside)
                throw std::invalid_argument(file+": excluded node is outside animation root "+layer.root);
        }
    }
};

inline glm::quat parentRotation(const Rig& rig, const std::vector<Joint>& pose, size_t root) {
    glm::quat result(1,0,0,0);
    size_t count=0;
    int index = rig.nodes.at(root).parent;
    while (index>=0) {
        if (++count>pose.size()) throw std::runtime_error("cyclic rotation hierarchy");
        const auto& n = rig.nodes.at(size_t(index));
        if (n.baked) {
            glm::mat3 basis(n.matrix);
            for (int col=0;col<3;++col) basis[col]=glm::normalize(basis[col]);
            if (!(glm::determinant(basis)>.999f))
                throw std::invalid_argument("modelSpaceRotation needs an orthogonal parent frame");
            result=glm::quat_cast(basis)*result;
        } else
            result = pose.at(size_t(index)).rotation * result;
        index=n.parent;
    }
    return glm::normalize(result);
}

inline void apply(const Rig& rig, std::vector<Joint>& base, const AnimationLayer3D& layer, const Mask& mask,
                  const std::vector<Joint>& target, const std::vector<Joint>& reference) {
    const float w=layer.weight;
    // A clip need not key all channels in its mask. Untouched channels
    // retain the pose below this layer, even with a partial reference clip.
    rig.clips().at(layer.animation).eachChannel([&](size_t i, Track::Channel channel) {
        if (mask.branches.at(i) != Mask::Inside)
            return;
        auto& n=base[i];
        const auto& t=target[i];
        const auto& r = reference.empty() ? static_cast<const Joint&>(rig.nodes[i]) : reference[i];
        switch (channel) {
        case Track::Translation:
            n.translation=layer.additive?n.translation+(t.translation-r.translation)*w:
                                        glm::mix(n.translation,t.translation,w);
            break;
        case Track::Scale:
            n.scale=layer.additive?n.scale+(t.scale-r.scale)*w:glm::mix(n.scale,t.scale,w);
            break;
        case Track::Rotation: {
            auto rotation=t.rotation;
            if (layer.additive)
                rotation=n.rotation*glm::conjugate(r.rotation)*rotation;
            else if (i==mask.root && layer.modelSpaceRotation)
                rotation = glm::conjugate(parentRotation(rig, base, i)) * parentRotation(rig, target, i) * rotation;
            n.rotation=glm::normalize(glm::slerp(n.rotation,glm::normalize(rotation),w));
            break;
        }
        }
    });
}
} // namespace ifscape::animation::layers
