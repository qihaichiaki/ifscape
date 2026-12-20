#include "graph_state.hpp"
#include "layer.hpp"
#include <algorithm>
#include <cmath>
#include <set>
#include <stdexcept>

namespace ifscape::animation {
namespace {
glm::quat quat(Vec4 q) { return glm::normalize(glm::quat(q.w,q.x,q.y,q.z)); }
} // namespace
Mat4 Node::local(const Joint& pose) const {
    if (baked) return matrix;
    auto result = glm::mat4_cast(pose.rotation);
    result[0] *= pose.scale.x;
    result[1] *= pose.scale.y;
    result[2] *= pose.scale.z;
    result[3] = Vec4(pose.translation, 1);
    return result;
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
LocalPose Rig::sample(const std::string& model, const std::string& name, float at, bool loop) const {
    LocalPose pose{{nodes.begin(), nodes.end()}, morphDefaults};
    if (name.empty())
        return pose;
    const auto found = clips().find(name);
    if (found == clips().end())
        throw std::runtime_error(model + ": unknown animation " + name);
    const auto& clip = found->second;
    float time = std::clamp(at, 0.f, clip.duration);
    if (loop && clip.duration > 0) {
        time = std::fmod(at, clip.duration);
        if (time < 0)
            time += clip.duration;
    }
    for (const auto& group : clip.linear)
        group.sample(time, pose.nodes);
    for (const Track& track : clip.tracks) {
        Joint& n = pose.nodes.at(track.node);
        const auto v = track.sample(time);
        switch (track.channel) {
        case Track::Translation:
            n.translation = Vec3(v);
            break;
        case Track::Scale:
            n.scale = Vec3(v);
            break;
        case Track::Rotation:
            n.rotation = quat(v);
            break;
        }
    }
    for (const auto& track : clip.morphs)
        track.sample(time, pose.morphs);
    return pose;
}
void LocalPose::blend(const LocalPose& target, float weight) {
    if (nodes.size() != target.nodes.size() || morphs.size() != target.morphs.size())
        throw std::invalid_argument("animation pose layout changed during transition");
    for (size_t i = 0; i < morphs.size(); ++i)
        morphs[i] = glm::mix(morphs[i], target.morphs[i], weight);
    for (size_t i = 0; i < nodes.size(); ++i) {
        auto& n = nodes[i];
        const auto& b = target.nodes[i];
        n.translation = glm::mix(n.translation, b.translation, weight);
        n.scale = glm::mix(n.scale, b.scale, weight);
        n.rotation = glm::normalize(glm::slerp(n.rotation, b.rotation, weight));
    }
}
LocalPose Rig::basePose(const Mesh& mesh, bool lod) const {
    // Mix both 1D players in local space. A rotating parent must carry its
    // descendants along an arc even while a transition is interrupted.
    const auto player = [&](const auto& p) {
        auto pose = sample(mesh.model, p.animation, p.time, p.loop);
        if (!p.blendAnimation.empty() && p.blendWeight > 0)
            pose.blend(sample(mesh.model, p.blendAnimation, p.blendTime, p.blendLoop), std::min(1.f, p.blendWeight));
        return pose;
    };
    auto pose = player(mesh);
    if (mesh.graph && mesh.graph->transition) {
        const auto& t = *mesh.graph->transition;
        if (!t.capture)
            pose.blend(player(t), 1 - t.weight);
        else if (!lod)
            pose.blend(t.capture->main, 1 - t.weight);
        else if (mesh.lodModel == t.capture->lodModel && !t.capture->lod.nodes.empty())
            pose.blend(t.capture->lod, 1 - t.weight);
    }
    return pose;
}
Pose Rig::evaluate(const Mesh& mesh, bool lod) const {
    auto basePoseData = basePose(mesh, lod);
    auto& local = basePoseData.nodes;
    Pose pose;
    pose.morphs = std::move(basePoseData.morphs);
    Hierarchy fallback;
    if (hierarchy.order.size()!=nodes.size()) fallback.build(nodes);
    const auto& tree=fallback.order.empty()?hierarchy:fallback;
    if (mesh.layers.size()>8) throw std::invalid_argument(mesh.model+": too many animation layers");
    for (const auto& layer:mesh.layers) {
        const layers::Mask mask(*this,tree,layer,mesh.model);
        if (layer.weight==0) {
            for (const auto* name : {&layer.animation, &layer.reference})
                if (!name->empty() && !clips().contains(*name))
                    throw std::runtime_error(mesh.model + ": unknown animation " + *name);
            continue;
        }
        const auto target = sample(mesh.model, layer.animation, layer.time, layer.loop);
        LocalPose reference;
        if (!layer.reference.empty())
            reference = sample(mesh.model, layer.reference, layer.referenceTime, false);
        layers::apply(*this, local, layer, mask, target.nodes, reference.nodes);
        if (!pose.morphs.empty()) {
            const auto& base = layer.reference.empty() ? morphDefaults : reference.morphs;
            for (const auto& track : clips().at(layer.animation).morphs) {
                if (mask.branches.at(track.node)!=layers::Mask::Inside) continue;
                for (size_t i=track.offset;i<track.offset+track.count;++i) {
                    auto& v=pose.morphs[i];
                    v = layer.additive ? v + (target.morphs[i] - base[i]) * layer.weight
                                       : glm::mix(v, target.morphs[i], layer.weight);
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
        const auto& n = nodes[i];
        pose.matrices[i] = n.local(local[i]);
        if (n.parent>=0) pose.matrices[i]=pose.matrices[n.parent]*pose.matrices[i];
    }
    if (!mesh.constraints.empty() || (mesh.graph && mesh.graph->correction))
        constrain(mesh, pose, tree);
    for (const auto& skin:skins) {
        auto& palette=pose.palettes.emplace_back();
        palette.reserve(skin.nodes.size());
        for (size_t j=0;j<skin.nodes.size();++j)
            palette.push_back(pose.matrices[skin.nodes[j]]*skin.inverseBind[j]);
    }
    return pose;
}
} // namespace ifscape::animation
