#include "graph_state.hpp"
#include "inertia3d.hpp"
#include "layer.hpp"
#include "spring.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::animation {
namespace {
glm::quat quat(Vec4 q) { return glm::normalize(glm::quat(q.w,q.x,q.y,q.z)); }
void blendJoint(Joint& local, const Joint& target, float weight) {
    local.translation = glm::mix(local.translation, target.translation, weight);
    local.scale = glm::mix(local.scale, target.scale, weight);
    local.rotation = glm::normalize(glm::slerp(local.rotation, target.rotation, weight));
}
std::pair<const Clip*, float> clipAt(const Rig& rig, const std::string& model, const std::string& name, float at,
                                     bool loop) {
    if (name.empty())
        return {};
    const auto found = rig.clips().find(name);
    if (found == rig.clips().end())
        throw std::runtime_error(model + ": unknown animation " + name);
    const auto& clip = found->second;
    float time = std::clamp(at, 0.f, clip.duration);
    if (loop && clip.duration > 0) {
        time = std::fmod(at, clip.duration);
        if (time < 0)
            time += clip.duration;
    }
    return {&clip, time};
}
bool prepareCursors(const Rig& rig, const Mesh& mesh, PoseWorkspace& work) {
    // Bulk inspection can walk most of a skeleton. Once over half the
    // branches were needed, the contiguous channel loops usually win.
    // Reconsider on every pose without changing any sampled values.
    if (work.resolved.size() == rig.nodes.size() &&
        size_t(std::count(work.resolved.begin(), work.resolved.end(), uint8_t{1})) > rig.nodes.size() / 2)
        return false;
    const auto append = [&](const auto& name, float at, bool loop) {
        const auto [clip, time] = clipAt(rig, mesh.model, name, at, loop);
        if (!clip)
            return true;
        if (!clip->tracks.empty() || !clip->morphs.empty())
            return false;
        for (const auto& group : clip->linear) {
            if (group.columns.empty() || group.columns.size() > rig.nodes.size())
                return false;
            work.cursors.push_back(group.locate(time));
        }
        return true;
    };
    if (!append(mesh.animation, mesh.time, mesh.loop))
        return false;
    work.blendStart = work.cursors.size();
    work.blendWeight = 0;
    if (!mesh.blendAnimation.empty() && mesh.blendWeight > 0) {
        if (!append(mesh.blendAnimation, mesh.blendTime, mesh.blendLoop))
            return false;
        work.blendWeight = std::min(1.f, mesh.blendWeight);
    }
    return !work.cursors.empty();
}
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
    LocalPose pose;
    sample(pose, model, name, at, loop);
    return pose;
}
void Rig::sample(LocalPose& pose, const std::string& model, const std::string& name, float at, bool loop) const {
    pose.nodes.assign(nodes.begin(), nodes.end());
    pose.morphs = morphDefaults;
    const auto [source, time] = clipAt(*this, model, name, at, loop);
    if (!source)
        return;
    const auto& clip = *source;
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
}
void LocalPose::blend(const LocalPose& target, float weight) {
    if (nodes.size() != target.nodes.size() || morphs.size() != target.morphs.size())
        throw std::invalid_argument("animation pose layout changed during transition");
    for (size_t i = 0; i < morphs.size(); ++i)
        morphs[i] = glm::mix(morphs[i], target.morphs[i], weight);
    for (size_t i = 0; i < nodes.size(); ++i)
        blendJoint(nodes[i], target.nodes[i], weight);
}
LocalPose Rig::basePose(const Mesh& mesh, bool lod) const {
    PoseWorkspace work;
    basePose(work, mesh, lod);
    return std::move(work.base);
}
void Rig::basePose(PoseWorkspace& work, const Mesh& mesh, bool lod) const {
    // Mix both 1D players in local space. A rotating parent must carry its
    // descendants along an arc even while a transition is interrupted.
    const auto player = [&](const auto& p, LocalPose& pose) {
        sample(pose, mesh.model, p.animation, p.time, p.loop);
        if (!p.blendAnimation.empty() && p.blendWeight > 0) {
            sample(work.blend, mesh.model, p.blendAnimation, p.blendTime, p.blendLoop);
            pose.blend(work.blend, std::min(1.f, p.blendWeight));
        }
    };
    auto& pose = work.base;
    player(mesh, pose);
    if (mesh.graph && mesh.graph->transition) {
        const auto& t = *mesh.graph->transition;
        if (!t.capture) {
            player(t, work.target);
            pose.blend(work.target, 1 - t.weight);
        } else if (!lod || (mesh.lodModel == t.capture->lodModel && !t.capture->lod.nodes.empty())) {
            const auto& source = lod ? t.capture->lod : t.capture->main;
            const auto& drift = lod ? t.capture->lodDrift : t.capture->drift;
            if (t.drift > 0 && !drift.bones.empty()) {
                work.target = source;
                drift.apply(work.target, t.drift);
                pose.blend(work.target, 1 - t.weight);
            } else {
                pose.blend(source, 1 - t.weight);
            }
        }
    }
}
Pose Rig::evaluate(const Mesh& mesh, bool lod) const {
    Pose pose;
    PoseWorkspace work;
    evaluate(mesh, lod, pose, work, PoseOutput::Skin);
    return pose;
}
void Rig::layerPose(const Mesh& mesh, bool lod, Pose& pose, PoseWorkspace& work, const Hierarchy& tree) const {
    work.cursors.clear();
    basePose(work, mesh, lod);
    auto& local = work.base.nodes;
    pose.morphs.swap(work.base.morphs);
    if (mesh.layers.size()>AnimationLayer3D::limit) throw std::invalid_argument(mesh.model+": too many animation layers");
    for (const auto& layer:mesh.layers) {
        // The resolved flags are only live after this pose is composed.
        layer.validate();
        const layers::Mask mask(*this, tree, layer.root, layer.exclude, mesh.model, work.resolved);
        if (layer.weight==0) {
            for (const auto* name : {&layer.animation, &layer.reference})
                if (!name->empty() && !clips().contains(*name))
                    throw std::runtime_error(mesh.model + ": unknown animation " + *name);
            continue;
        }
        auto& target = work.target;
        auto& reference = work.blend;
        sample(target, mesh.model, layer.animation, layer.time, layer.loop);
        if (!layer.reference.empty())
            sample(reference, mesh.model, layer.reference, layer.referenceTime, false);
        else
            reference.nodes.clear();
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
}
void Rig::evaluate(const Mesh& mesh, bool lod, Pose& pose, PoseWorkspace& work, PoseOutput output) const {
    const bool constrained = !appends.empty() || !mesh.constraints.empty() || (mesh.graph && mesh.graph->correction);
    const bool secondary = mesh.springs && !lod && (output == PoseOutput::Skin || output == PoseOutput::Sockets);
    work.cursors.clear();
    if (output == PoseOutput::Sockets && !constrained && !secondary && !mesh.inertia && mesh.layers.empty() &&
        mesh.morphs.empty() && morphDefaults.empty() && !(mesh.graph && mesh.graph->transition) &&
        hierarchy.order.size() == nodes.size() && prepareCursors(*this, mesh, work)) {
        // Locate key intervals once. resolveJoint samples each ancestor once,
        // even if several held items and body probes ask for this same pose.
        work.base.nodes.resize(nodes.size());
        work.base.morphs.clear();
        work.resolved.assign(nodes.size(), 0);
        pose.matrices.resize(nodes.size());
        pose.morphs.clear();
        pose.palettes.clear();
        return;
    }
    Hierarchy fallback;
    if (hierarchy.order.size()!=nodes.size()) fallback.build(nodes);
    const auto& tree=fallback.order.empty()?hierarchy:fallback;
    layerPose(mesh, lod, pose, work, tree);
    if (mesh.inertia && !lod)
        applyInertia(mesh, work.base);
    if (!mesh.morphs.empty()) {
        auto& seen = work.resolved;
        seen.assign(pose.morphs.size(), 0);
        for (const auto& value:mesh.morphs) {
            const auto index=morphIndex(value.node,value.target);
            if (seen.at(index))
                throw std::invalid_argument(mesh.model + ": duplicate morph override");
            seen[index] = 1;
            pose.morphs.at(index)=value.weight;
        }
    }
    for (const auto weight:pose.morphs)
        if (!std::isfinite(weight)) throw std::invalid_argument(mesh.model+": non-finite morph weight");
    pose.matrices.resize(nodes.size());
    if (output == PoseOutput::Sockets && !constrained && !secondary) {
        // A few queried attachments typically touch one limb and the spine.
        // Keep identical local interpolation, form only requested chains.
        work.resolved.assign(nodes.size(), 0);
        pose.palettes.clear();
        return;
    }
    work.resolved.clear();
    for (const auto i : tree.order)
        transform(pose, work.base, i);
    if (constrained)
        constrain(mesh, pose, tree);
    if (secondary)
        applyDrives(mesh, pose, tree);
    if (!appends.empty() && output != PoseOutput::SpringBase)
        appendPose(pose, tree);
    if (secondary)
        applySprings(mesh, pose);
    if (output != PoseOutput::Skin) {
        pose.palettes.clear();
        return;
    }
    skin(pose);
}
void Rig::skin(Pose& pose) const {
    pose.palettes.resize(skins.size());
    for (size_t i = 0; i < skins.size(); ++i) {
        const auto& skin = skins[i];
        auto& palette = pose.palettes[i];
        palette.resize(skin.nodes.size());
        for (size_t j=0;j<skin.nodes.size();++j)
            palette[j] = pose.matrices[skin.nodes[j]] * skin.inverseBind[j];
    }
}
void Rig::transform(Pose& pose, const LocalPose& local, size_t i) const {
    const auto& n = nodes[i];
    pose.matrices[i] = n.local(local.nodes[i]);
    if (n.parent >= 0)
        pose.matrices[i] = pose.matrices[n.parent] * pose.matrices[i];
}
void Rig::resolveJoint(Pose& pose, PoseWorkspace& work, size_t node) const {
    if (work.resolved.empty() || work.resolved.at(node))
        return;
    work.chain.clear();
    // No recursion even when a file contains a very deep hierarchy.
    for (size_t i = node; !work.resolved[i]; i = size_t(nodes[i].parent)) {
        work.chain.push_back(i);
        if (nodes[i].parent < 0)
            break;
    }
    for (auto i = work.chain.rbegin(); i != work.chain.rend(); ++i) {
        if (!work.cursors.empty()) {
            auto& local = work.base.nodes[*i];
            local = nodes[*i];
            for (size_t k = 0; k < work.blendStart; ++k)
                work.cursors[k].apply(*i, local);
            if (work.blendWeight > 0) {
                Joint target = nodes[*i];
                for (size_t k = work.blendStart; k < work.cursors.size(); ++k)
                    work.cursors[k].apply(*i, target);
                blendJoint(local, target, work.blendWeight);
            }
        }
        transform(pose, work.base, *i);
        work.resolved[*i] = 1;
    }
}
} // namespace ifscape::animation
