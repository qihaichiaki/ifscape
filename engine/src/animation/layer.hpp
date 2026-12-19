#pragma once

#include "rig.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape::animation::layers {
// glTF does not require a parent to come before its children. Propagate
// membership once per node without building an adjacency list per actor.
struct Mask {
    enum Branch : int8_t { Unknown, Visiting, Outside, Inside, Excluded };
    std::vector<Branch> branches;
    size_t root;
    Mask(const Rig& rig,const AnimationLayer3D& layer,const std::string& file)
        : branches(rig.nodes.size()),root(rig.nodes.size()) {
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
        const auto visit=[&](const auto& self,size_t i)->Branch {
            auto& b=branches.at(i);
            if (b==Visiting) throw std::runtime_error("cyclic glTF mask");
            if (b!=Unknown) return b;
            b=Visiting;
            const auto parent=rig.nodes[i].parent;
            return b=parent<0?(layer.root.empty()?Inside:Outside):self(self,size_t(parent));
        };
        for (size_t i=0;i<branches.size();++i) visit(visit,i);
        for (const auto& name:layer.exclude) {
            const auto parent=rig.nodes[find(name)].parent;
            if (!layer.root.empty() && (parent<0 || branches[parent]==Outside))
                throw std::invalid_argument(file+": exclusion outside animation root: "+name);
        }
    }
};

inline glm::quat parentRotation(const std::vector<Node>& pose,size_t root) {
    glm::quat result(1,0,0,0);
    size_t count=0;
    int index=pose.at(root).parent;
    while (index>=0) {
        if (++count>pose.size()) throw std::runtime_error("cyclic rotation hierarchy");
        const auto& n=pose.at(size_t(index));
        if (n.baked) {
            glm::mat3 basis(n.matrix);
            for (int col=0;col<3;++col) basis[col]=glm::normalize(basis[col]);
            if (!(glm::determinant(basis)>.999f))
                throw std::invalid_argument("modelSpaceRotation needs an orthogonal parent frame");
            result=glm::quat_cast(basis)*result;
        } else result=n.rotation*result;
        index=n.parent;
    }
    return glm::normalize(result);
}

inline void apply(const Rig& rig,std::vector<Node>& base,const AnimationLayer3D& layer,const Mask& mask,
                  const std::vector<Node>& target,const std::vector<Node>& reference) {
    const float w=layer.weight;
    // A clip need not key all channels in its mask. Untouched channels
    // retain the pose below this layer, even with a partial reference clip.
    const auto& tracks=rig.clips.at(layer.animation).tracks;
    for (const auto& track:tracks) {
        const auto i=track.node;
        if (mask.branches.at(i)!=Mask::Inside) continue;
        auto& n=base[i];
        const auto& t=target[i];
        const auto& r=reference[i];
        switch (track.channel) {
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
                rotation=glm::conjugate(parentRotation(base,i))*parentRotation(target,i)*rotation;
            n.rotation=glm::normalize(glm::slerp(n.rotation,glm::normalize(rotation),w));
            break;
        }
        }
    }
}
} // namespace ifscape::animation::layers
