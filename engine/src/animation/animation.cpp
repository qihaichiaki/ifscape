#include "rig.hpp"
#include "layer.hpp"
#include <glm/gtc/matrix_transform.hpp>
#include <algorithm>
#include <cmath>
#include <set>
#include <stdexcept>

namespace ifscape::animation {
namespace {
glm::quat quat(Vec4 q) { return glm::normalize(glm::quat(q.w,q.x,q.y,q.z)); }
} // namespace
Mat4 Node::local() const {
    if (baked) return matrix;
    return glm::translate(Mat4(1),translation)*glm::mat4_cast(rotation)*glm::scale(Mat4(1),scale);
}
Vec4 Track::sample(float time) const {
    const auto stride=curve==Cubic?3u:1u;
    const auto value=[&](size_t k){return values[k*stride+stride/2];};
    const auto found=std::upper_bound(times.begin(),times.end(),time);
    if (found==times.begin()) return value(0);
    const auto k=size_t(found-times.begin())-1;
    if (found==times.end() || curve==Step) return value(k);
    const float delta=times[k+1]-times[k];
    const float t=delta>0?(time-times[k])/delta:0;
    const Vec4 a=value(k), b=value(k+1);
    if (curve==Cubic) {
        const float t2=t*t,t3=t2*t;
        const Vec4 result=(2*t3-3*t2+1)*a+(t3-2*t2+t)*delta*values[k*3+2]+
                          (-2*t3+3*t2)*b+(t3-t2)*delta*values[(k+1)*3];
        return channel==Rotation?glm::normalize(result):result;
    }
    if (channel!=Rotation) return glm::mix(a,b,t);
    const auto q=glm::slerp(quat(a),quat(b),t);
    return {q.x,q.y,q.z,q.w};
}
Pose Rig::evaluate(const Mesh& mesh) const {
    const auto sample=[&](const std::string& name,float at,bool loop,std::vector<float>& weights) {
        std::vector<Node> local=nodes;
        if (!morphDefaults.empty()) weights=morphDefaults;
        if (name.empty()) return local;
        const auto found=clips.find(name);
        if (found==clips.end()) throw std::runtime_error(mesh.model+": unknown animation "+name);
        const auto& clip=found->second;
        float time=std::clamp(at,0.f,clip.duration);
        if (loop && clip.duration>0) {
            time=std::fmod(at,clip.duration);
            if (time<0) time+=clip.duration;
        }
        for (const Track& track:clip.tracks) {
            Node& n=local.at(track.node);
            const auto v=track.sample(time);
            switch (track.channel) {
            case Track::Translation: n.translation=Vec3(v); break;
            case Track::Scale: n.scale=Vec3(v); break;
            case Track::Rotation: n.rotation=quat(v); break;
            }
        }
        for (const auto& track:clip.morphs) track.sample(time,weights);
        return local;
    };
    Pose pose;
    std::vector<float> mixWeights,refWeights;
    auto local=sample(mesh.animation,mesh.time,mesh.loop,pose.morphs);
    if (!mesh.blendAnimation.empty() && mesh.blendWeight>0) {
        // Blend local TRS before traversing the hierarchy so distant joints
        // follow a rotating parent along an arc rather than a straight line.
        const auto target=sample(mesh.blendAnimation,mesh.blendTime,mesh.blendLoop,mixWeights);
        const auto t=std::min(1.f,mesh.blendWeight);
        for (size_t i=0;i<pose.morphs.size();++i) pose.morphs[i]=glm::mix(pose.morphs[i],mixWeights[i],t);
        for (size_t i=0;i<local.size();++i) {
            auto& n=local[i];
            n.translation=glm::mix(n.translation,target[i].translation,t);
            n.scale=glm::mix(n.scale,target[i].scale,t);
            n.rotation=glm::normalize(glm::slerp(n.rotation,target[i].rotation,t));
        }
    }
    Hierarchy fallback;
    if (hierarchy.order.size()!=nodes.size()) fallback.build(nodes);
    const auto& tree=fallback.order.empty()?hierarchy:fallback;
    if (mesh.layers.size()>8) throw std::invalid_argument(mesh.model+": too many animation layers");
    for (const auto& layer:mesh.layers) {
        const layers::Mask mask(*this,tree,layer,mesh.model);
        if (layer.weight==0) {
            for (const auto* name:{&layer.animation,&layer.reference}) if (!name->empty() && !clips.contains(*name))
                throw std::runtime_error(mesh.model+": unknown animation "+*name);
            continue;
        }
        const auto target=sample(layer.animation,layer.time,layer.loop,mixWeights);
        if (layer.reference.empty()) layers::apply(*this,local,layer,mask,target,nodes);
        else layers::apply(*this,local,layer,mask,target,sample(layer.reference,layer.referenceTime,false,refWeights));
        if (!pose.morphs.empty()) {
            const auto& base=layer.reference.empty()?morphDefaults:refWeights;
            for (const auto& track:clips.at(layer.animation).morphs) {
                if (mask.branches.at(track.node)!=layers::Mask::Inside) continue;
                for (size_t i=track.offset;i<track.offset+track.count;++i) {
                    auto& v=pose.morphs[i];
                    v=layer.additive?v+(mixWeights[i]-base[i])*layer.weight:glm::mix(v,mixWeights[i],layer.weight);
                }
            }
        }
    }
    if (!mesh.morphs.empty()) {
        std::set<size_t> seen;
        for (const auto& value:mesh.morphs) {
            const auto index=morphIndex(value.node,value.target);
            if (!seen.insert(index).second) throw std::invalid_argument(mesh.model+": duplicate morph override");
            pose.morphs.at(index)=value.weight;
        }
    }
    for (const auto weight:pose.morphs)
        if (!std::isfinite(weight)) throw std::invalid_argument(mesh.model+": non-finite morph weight");
    pose.matrices.resize(nodes.size());
    for (const auto i:tree.order) {
        const auto& n=local[i];
        pose.matrices[i]=n.local();
        if (n.parent>=0) pose.matrices[i]=pose.matrices[n.parent]*pose.matrices[i];
    }
    if (!mesh.constraints.empty()) constrain(mesh,pose,tree);
    for (const auto& skin:skins) {
        auto& palette=pose.palettes.emplace_back();
        palette.reserve(skin.nodes.size());
        for (size_t j=0;j<skin.nodes.size();++j)
            palette.push_back(pose.matrices[skin.nodes[j]]*skin.inverseBind[j]);
    }
    return pose;
}
} // namespace ifscape::animation
