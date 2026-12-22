#include "document.hpp"
#include "graph_state.hpp"
#include "root_motion.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <stdexcept>

namespace ifscape::animation {
namespace {
void loadRig(Rig& model, const cgltf_data& data);
Assets::Motion loadClips(Rig& model, const cgltf_data& data);
void expect(bool ok, std::string_view error) {
    if (!ok)
        throw std::runtime_error(std::string(error));
}
void decodeName(char* text) {
    // cgltf owns a mutable copy of the JSON token, including escapes.
    // Resolve them once here so a material, bone or clip has exactly the
    // same name as in scene JSON, including UTF-16 surrogate pairs.
    if (!text || !std::strchr(text, '\\'))
        return;
    const auto name = Json::parse(std::string("\"") + text + "\"").get<std::string>();
    expect(name.size() <= std::strlen(text) && name.find('\0') == std::string::npos, "invalid glTF name");
    std::memcpy(text, name.c_str(), name.size() + 1);
}
} // namespace
std::string normalized(const std::string& file) {
    const auto path=pathFromUtf8(file).lexically_normal().generic_u8string();
    return {reinterpret_cast<const char*>(path.data()),path.size()};
}
cgltf_result readBuffer(const cgltf_memory_options* memory,const cgltf_file_options* options,
                        const char* path,cgltf_size* size,void** data) {
    if (!options->user_data)
        return cgltf_result_file_not_found;
    try {
        auto& assets=*static_cast<Assets*>(options->user_data);
        const auto& file=assets.bytes(normalized(path));
        if (file.size()<*size) return cgltf_result_data_too_short;
        // cgltf owns the buffer until document destruction, independent of the file cache.
        *data=memory->alloc_func?memory->alloc_func(memory->user_data,file.size()):std::malloc(file.size());
        if (!*data) return cgltf_result_out_of_memory;
        std::memcpy(*data,file.data(),file.size());
        *size=file.size();
        return cgltf_result_success;
    } catch (...) { return cgltf_result_file_not_found; }
}
namespace {
Document readDocument(Assets* assets, std::span<const uint8_t> bytes, const std::string& name, Rig* rig,
                      Assets::Names* dependencies) {
    cgltf_options options{};
    options.file.user_data = assets;
    options.file.read=readBuffer;
    cgltf_data* raw=nullptr;
    auto result=cgltf_parse(&options,bytes.data(),bytes.size(),&raw);
    expect(result==cgltf_result_success,"parse failed (cgltf "+std::to_string(result)+")");
    Document data(raw,cgltf_free);
    for (size_t i = 0; i < raw->materials_count; ++i)
        decodeName(raw->materials[i].name);
    for (size_t i = 0; i < raw->nodes_count; ++i)
        decodeName(raw->nodes[i].name);
    for (size_t i = 0; i < raw->animations_count; ++i)
        decodeName(raw->animations[i].name);
    for (size_t i=0;i<raw->meshes_count;++i)
        for (size_t j=0;j<raw->meshes[i].target_names_count;++j)
            decodeName(raw->meshes[i].target_names[j]);
    // A worker gets an immutable GLB, never a reference to the active
    // player's mutable file cache. Leave sidecars to the owning thread.
    if (!assets)
        for (size_t i = 0; i < raw->buffers_count; ++i) {
            const auto* uri = raw->buffers[i].uri;
            if (uri && !std::string_view(uri).starts_with("data:"))
                throw std::invalid_argument("external buffer in inline glTF");
        }
    result=cgltf_load_buffers(&options,raw,name.c_str());
    expect(result==cgltf_result_success,"cannot load buffers (cgltf "+std::to_string(result)+")");
    for (size_t i=0;i<raw->buffers_count;++i) expect(raw->buffers[i].data!=nullptr,"empty buffer");
    result=cgltf_validate(raw);
    expect(result==cgltf_result_success,"validation failed (cgltf "+std::to_string(result)+")");
    // The render model owns raw texture pointers after cgltf is released.
    // Record the same normalized keys as readBuffer and loadImage so that
    // an instance leaving another cell cannot retire their backing storage.
    Assets::Names files;
    const auto folder = name.substr(0, name.find_last_of('/') + 1);
    auto external = [&](const char* uri) {
        if (!uri || std::string_view(uri).starts_with("data:"))
            return false;
        std::string relative(uri);
        relative.resize(cgltf_decode_uri(relative.data()));
        files.insert(normalized(folder + relative));
        return true;
    };
    for (size_t i = 0; i < raw->buffers_count; ++i)
        external(raw->buffers[i].uri);
    if (rig) {
        loadRig(*rig, *raw);
        if (raw->animations_count)
            rig->library =
                assets ? assets->animations(name, files, [&] { return loadClips(*rig, *raw); }) : loadClips(*rig, *raw);
    }
    for (size_t i = 0; i < raw->images_count; ++i)
        if (!external(raw->images[i].uri))
            files.insert(name + "#" + std::to_string(i));
    if (assets)
        assets->dependencies(name, std::move(files));
    else
        *dependencies = std::move(files);
    return data;
}
} // namespace
Document openDocument(Assets& assets, const std::string& name, Rig* rig) {
    return readDocument(&assets, assets.bytes(name), name, rig, nullptr);
}
Document readInlineDocument(std::span<const uint8_t> bytes, const std::string& name, Rig& rig, Assets::Names& files) {
    return readDocument(nullptr, bytes, name, &rig, &files);
}
void Sockets::trim(const std::set<std::string>& keep) {
    last_ = Sample{};
    for (auto& item : attached_)
        item.reset();
    const auto unused = [&](const auto& item) { return !keep.contains(item.first); };
    std::erase_if(rigs_, unused);
    std::erase_if(layouts_, unused);
}
namespace {
void loadRig(Rig& model,const cgltf_data& data) {
    loadLayout(model, data);
    for (size_t i=0;i<data.nodes_count;++i) {
        const auto& node=data.nodes[i];
        if (node.mesh) loadMorphSlot(model,node,i);
        auto& n=model.nodes.emplace_back();
        if (node.parent) n.parent=int(cgltf_node_index(&data,node.parent));
        if (node.has_matrix) { n.baked=true; n.matrix=glm::make_mat4(node.matrix); }
        if (node.has_translation) n.translation=glm::make_vec3(node.translation);
        if (node.has_rotation) n.rotation=glm::normalize(glm::make_quat(node.rotation));
        if (node.has_scale) n.scale=glm::make_vec3(node.scale);
    }
    model.hierarchy.build(model.nodes);
    for (size_t i = 0; i < data.nodes_count; ++i)
        model.addAppend(i, data.nodes[i].extras.data);
    model.orderAppends();
    for (size_t i=0;i<data.skins_count;++i) {
        const auto& skin=data.skins[i];
        expect(skin.joints_count > 0 && skin.joints_count <= maxSkinJoints, "skin needs 1..256 joints");
        auto& rig=model.skins.emplace_back();
        for (size_t j=0;j<skin.joints_count;++j) {
            rig.nodes.push_back(cgltf_node_index(&data,skin.joints[j]));
            auto& bind=rig.inverseBind.emplace_back(1.f);
            if (skin.inverse_bind_matrices)
                expect(cgltf_accessor_read_float(skin.inverse_bind_matrices,j,glm::value_ptr(bind),16),"bad inverse bind");
        }
    }
}
Assets::Motion loadClips(Rig& model, const cgltf_data& data) {
    ClipLibrary::Entries entries;
    for (size_t i=0;i<data.animations_count;++i) {
        const auto& a=data.animations[i];
        auto& clip = entries[a.name ? std::string(a.name) : std::to_string(i)];
        clip.root = RootCurve::read(a.extras.data, a.name ? a.name : std::to_string(i));
        for (size_t j=0;j<a.channels_count;++j) {
            const auto& ch=a.channels[j];
            if (!ch.target_node) continue;
            if (ch.target_path==cgltf_animation_path_type_weights) {
                loadMorphTrack(model,clip,ch,cgltf_node_index(&data,ch.target_node));
                continue;
            }
            auto& track=clip.tracks.emplace_back();
            track.node=cgltf_node_index(&data,ch.target_node);
            track.channel=ch.target_path==cgltf_animation_path_type_translation?Track::Translation:
                          ch.target_path==cgltf_animation_path_type_rotation?Track::Rotation:Track::Scale;
            const auto& s=*ch.sampler;
            track.curve=s.interpolation==cgltf_interpolation_type_step?Track::Step:
                        s.interpolation==cgltf_interpolation_type_cubic_spline?Track::Cubic:Track::Linear;
            expect(s.input->count && s.output->count==s.input->count*(track.curve==Track::Cubic?3:1),"bad channel length");
            track.times.resize(s.input->count);
            expect(cgltf_accessor_unpack_floats(s.input,track.times.data(),track.times.size())==track.times.size(),"missing key times");
            expect(std::is_sorted(track.times.begin(),track.times.end()),"unsorted animation keys");
            track.values.resize(s.output->count,Vec4(0));
            for (size_t k=0;k<s.output->count;++k)
                expect(cgltf_accessor_read_float(s.output,k,glm::value_ptr(track.values[k]),4),"bad animation sample");
            clip.duration=std::max(clip.duration,track.times.back());
        }
    }
    for (auto& [name, clip] : entries)
        clip.pack();
    return std::make_shared<const ClipLibrary>(std::move(entries));
}
} // namespace
Rig Rig::load(Assets& assets,const std::string& file) {
#ifndef __EMSCRIPTEN__
    if (const auto* ready = assets.warmMedia(file).rig) {
        Rig result = *ready;
        assets.bytes(file);
        if (result.library)
            result.library = assets.animations(file, {}, [&] { return result.library; });
        return result;
    }
#endif
    Rig result;
    openDocument(assets, file, &result);
    result.bindPose=result.evaluate({});
    return result;
}
const Rig& Sockets::rig(Assets& assets, const std::string& file) {
    auto it = rigs_.find(file);
    if (it == rigs_.end()) {
        it = rigs_.emplace(file, Rig::load(assets, file)).first;
        layouts_.erase(file);
    }
    return it->second;
}
Mat4 Sockets::sample(Assets& assets,const World& world,const std::string& id,std::string_view node) {
    const auto& entity=world.get(id);
    if (!entity.mesh) throw std::invalid_argument(id+": socket requires a mesh");
    const auto& mesh=*entity.mesh;
    if (mesh.model.starts_with("@")) throw std::invalid_argument(id+": primitives have no sockets");
    const auto& rig=this->rig(assets,mesh.model);
    const auto base = world.matrix(id);
    size_t index;
    try {
        index = rig.resolve(node, mesh.model);
    } catch (const std::invalid_argument& e) {
        throw std::invalid_argument(id + ": " + e.what());
    }
    return base * pose(rig, mesh, index, entity.instance).matrices.at(index);
}
Mat4 Sockets::attachment(Assets& assets, const Entity& owner, std::string_view node) {
    const auto& mesh = *owner.mesh;
    const auto& model = rig(assets, mesh.model);
    const auto index = model.resolve(node, mesh.model);
    return pose(model, mesh, index, owner.instance).matrices.at(index);
}
float Sockets::morph(Assets& assets,const Mesh& mesh,std::string_view node,std::string_view target) {
    const auto& r=rig(assets,mesh.model);
    const auto index=r.morphIndex(node,target);
    return pose(r,mesh).morphs.at(index);
}
const Pose& Sockets::pose(const Rig& rig, const Mesh& mesh, std::optional<size_t> node, uint64_t instance) {
    // Draw order, shadows and audio may visit several owners in turn.
    // Bounded, lazily allocated slots; collisions only cost reevaluation.
    // Never cache solely by tick: graph, constraint and editor changes can
    // each produce multiple poses of the same owner in one tick.
    auto* entry = &last_;
    if (instance && rig.nodes.size() <= 512) {
        auto& slot = attached_[instance % attached_.size()];
        if (!slot)
            slot = std::make_unique<Sample>();
        entry = slot.get();
    }
    auto& s = *entry;
    const auto* transition = mesh.graph ? mesh.graph->transition.get() : nullptr;
    const auto* correction = mesh.graph ? mesh.graph->correction.get() : nullptr;
    if (mesh.animation.empty() && mesh.blendAnimation.empty() && mesh.layers.empty() &&
        mesh.constraints.empty() && mesh.morphs.empty() && !mesh.springs && !mesh.inertia) return rig.bindPose;
    if (s.rig != &rig || s.transition.get() != transition || s.correction.get() != correction ||
        s.clip != mesh.animation || s.blend != mesh.blendAnimation || s.time != mesh.time ||
        s.blendTime != mesh.blendTime || s.weight != mesh.blendWeight || s.loop != mesh.loop ||
        s.blendLoop != mesh.blendLoop || s.layers != mesh.layers || s.constraints != mesh.constraints ||
        s.morphs != mesh.morphs || s.springs != mesh.springs || s.inertia != mesh.inertia) {
        // Invalidate before updating in place. A rejected constraint or
        // clip must never leave a partially updated result under an old key.
        s.rig = nullptr;
        rig.evaluate(mesh, false, s.pose, s.work, PoseOutput::Sockets);
        s.clip = mesh.animation;
        s.blend = mesh.blendAnimation;
        s.time = mesh.time;
        s.blendTime = mesh.blendTime;
        s.weight = mesh.blendWeight;
        s.loop = mesh.loop;
        s.blendLoop = mesh.blendLoop;
        s.layers = mesh.layers;
        s.constraints = mesh.constraints;
        s.morphs = mesh.morphs;
        s.springs = mesh.springs;
        s.inertia = mesh.inertia;
        s.transition = mesh.graph ? mesh.graph->transition : nullptr;
        s.correction = mesh.graph ? mesh.graph->correction : nullptr;
        s.rig = &rig;
    }
    if (node)
        rig.resolveJoint(s.pose, s.work, *node);
    return s.pose;
}
} // namespace ifscape::animation
