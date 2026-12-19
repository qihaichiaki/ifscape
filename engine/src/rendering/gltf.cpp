#include "model.hpp"
#include <cgltf.h>
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <stdexcept>

namespace ifscape::render {
namespace {
using Doc=std::unique_ptr<cgltf_data,decltype(&cgltf_free)>;
void expect(bool ok,const std::string& error) {
    if (!ok) throw std::runtime_error(error);
}
std::string normalized(const std::string& file) {
    const auto path=pathFromUtf8(file).lexically_normal().generic_u8string();
    return {reinterpret_cast<const char*>(path.data()),path.size()};
}
cgltf_result readBuffer(const cgltf_memory_options* memory,const cgltf_file_options* options,
                        const char* path,cgltf_size* size,void** data) {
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
Doc open(Assets& assets,const std::string& name) {
    cgltf_options options{};
    options.file.user_data=&assets;
    options.file.read=readBuffer;
    cgltf_data* raw=nullptr;
    const auto& bytes=assets.bytes(name);
    auto result=cgltf_parse(&options,bytes.data(),bytes.size(),&raw);
    expect(result==cgltf_result_success,"parse failed (cgltf "+std::to_string(result)+")");
    Doc data(raw,cgltf_free);
    result=cgltf_load_buffers(&options,raw,name.c_str());
    expect(result==cgltf_result_success,"cannot load buffers (cgltf "+std::to_string(result)+")");
    for (size_t i=0;i<raw->buffers_count;++i) expect(raw->buffers[i].data!=nullptr,"empty buffer");
    result=cgltf_validate(raw);
    expect(result==cgltf_result_success,"validation failed (cgltf "+std::to_string(result)+")");
    return data;
}
const Texture* loadImage(Textures& bank,const cgltf_data& data,const cgltf_texture_view& view,const std::string& path) {
    if (!view.texture) return nullptr;
    const auto* image=view.texture->image;
    expect(image!=nullptr && view.texcoord==0,"expected PNG/JPEG at TEXCOORD_0");
    const auto key=path+"#"+std::to_string(cgltf_image_index(&data,image));
    if (image->buffer_view) {
        const auto* v=image->buffer_view;
        return &bank.embedded(key,{cgltf_buffer_view_data(v),v->size});
    }
    expect(image->uri!=nullptr,"image without source");
    std::string uri(image->uri);
    if (uri.starts_with("data:")) {
        const auto sep=uri.find(";base64,");
        expect(sep!=std::string::npos,"only base64 image data is supported");
        const auto payload=uri.substr(sep+8);
        expect(!payload.empty() && payload.size()%4==0,"bad base64 length");
        const size_t n=(payload.size()/4)*3-(payload.ends_with("==")?2:payload.ends_with("=")?1:0);
        cgltf_options options{};
        void* bytes=nullptr;
        expect(cgltf_load_buffer_base64(&options,n,payload.c_str(),&bytes)==cgltf_result_success,"bad base64 image");
        std::unique_ptr<void,decltype(&std::free)> owner(bytes,std::free);
        return &bank.embedded(key,{static_cast<const uint8_t*>(bytes),n});
    }
    uri.resize(cgltf_decode_uri(uri.data()));
    const auto folder=path.substr(0,path.find_last_of('/')+1);
    return &bank.get(normalized(folder+uri),true);
}
Material material(Textures& bank,const cgltf_data& data,const cgltf_material* src,const std::string& file) {
    Material out;
    if (!src) return out;
    const auto& p=src->pbr_metallic_roughness;
    out.base=loadImage(bank,data,p.base_color_texture,file);
    out.metalRough=loadImage(bank,data,p.metallic_roughness_texture,file);
    out.glow=loadImage(bank,data,src->emissive_texture,file);
    out.normal=loadImage(bank,data,src->normal_texture,file);
    out.occlusion=loadImage(bank,data,src->occlusion_texture,file);
    out.normalScale=src->normal_texture.scale;
    out.occlusionStrength=src->occlusion_texture.scale;
    out.factor=glm::make_vec4(p.base_color_factor);
    out.metallic=p.metallic_factor; out.roughness=p.roughness_factor;
    out.doubleSided=src->double_sided!=0; out.unlit=src->unlit!=0;
    out.blend=src->alpha_mode==cgltf_alpha_mode_blend;
    out.cutoff=src->alpha_mode==cgltf_alpha_mode_mask?src->alpha_cutoff:0;
    out.emissive=glm::make_vec3(src->emissive_factor);
    if (src->has_emissive_strength) out.emissive*=src->emissive_strength.emissive_strength;
    return out;
}
void loadGeometry(Primitive& dst,const cgltf_primitive& primitive,size_t joints) {
    expect(primitive.type==cgltf_primitive_type_triangles && !primitive.has_draco_mesh_compression,
           "expected uncompressed triangle mesh");
    const auto attribute=[&](cgltf_attribute_type type){return cgltf_find_accessor(&primitive,type,0);};
    const auto* position=attribute(cgltf_attribute_type_position);
    expect(position && position->count>0,"POSITION missing");
    std::vector<MeshVertex> vertices(position->count);
    auto fill=[&](cgltf_attribute_type type,auto field,int minDim,int maxDim) {
        const auto* accessor=attribute(type);
        if (!accessor) return;
        const int dim=int(cgltf_num_components(accessor->type));
        expect(accessor->count==vertices.size() && dim>=minDim && dim<=maxDim,"invalid attribute shape");
        std::vector<float> data(vertices.size()*dim);
        expect(cgltf_accessor_unpack_floats(accessor,data.data(),data.size())==data.size(),"invalid attribute");
        for (size_t i=0;i<vertices.size();++i)
            std::copy_n(data.data()+i*dim,dim,glm::value_ptr(vertices[i].*field));
    };
    fill(cgltf_attribute_type_position,&MeshVertex::position,3,3);
    fill(cgltf_attribute_type_normal,&MeshVertex::normal,3,3);
    fill(cgltf_attribute_type_tangent,&MeshVertex::tangent,4,4);
    fill(cgltf_attribute_type_color,&MeshVertex::color,3,4);
    fill(cgltf_attribute_type_texcoord,&MeshVertex::uv,2,2);
    if (joints) {
        expect(attribute(cgltf_attribute_type_joints) && attribute(cgltf_attribute_type_weights),"missing skin attributes");
        fill(cgltf_attribute_type_joints,&MeshVertex::joints,4,4);
        fill(cgltf_attribute_type_weights,&MeshVertex::weights,4,4);
        for (auto& v:vertices) {
            const float sum=glm::dot(v.weights,Vec4(1));
            if (sum<=0 || glm::any(glm::greaterThanEqual(v.joints,Vec4(float(joints)))) ||
                glm::any(glm::lessThan(v.joints,Vec4(0)))) throw std::runtime_error("invalid joint weights or indices");
            v.weights/=sum;
        }
    }
    const auto* index=primitive.indices;
    std::vector<uint32_t> indices(index?index->count:position->count);
    expect(indices.size()%3==0 && (!index || !index->is_sparse),"expected triangle index data");
    for (size_t i=0;i<indices.size();++i) {
        const auto k=index?cgltf_accessor_read_index(index,i):i;
        if (k>=vertices.size()) throw std::runtime_error("index outside vertex buffer");
        indices[i]=uint32_t(k);
    }
    if (!attribute(cgltf_attribute_type_normal)) {
        for (auto& v:vertices) v.normal=Vec3(0);
        for (size_t i=0;i<indices.size();i+=3) {
            auto& a=vertices[indices[i]]; auto& b=vertices[indices[i+1]]; auto& c=vertices[indices[i+2]];
            const auto normal=glm::cross(b.position-a.position,c.position-a.position);
            a.normal+=normal; b.normal+=normal; c.normal+=normal;
        }
        for (auto& v:vertices) v.normal=glm::length(v.normal)>1e-8f?glm::normalize(v.normal):Vec3(0,1,0);
    }
    dst.upload(vertices,indices);
}

void loadRig(Model& model,const cgltf_data& data) {
    for (size_t i=0;i<data.nodes_count;++i) {
        const auto& node=data.nodes[i];
        if (node.name && *node.name) model.nodeNames.try_emplace(node.name,i);
        auto& n=model.nodes.emplace_back();
        if (node.parent) n.parent=int(cgltf_node_index(&data,node.parent));
        if (node.has_matrix) { n.baked=true; n.matrix=glm::make_mat4(node.matrix); }
        if (node.has_translation) n.translation=glm::make_vec3(node.translation);
        if (node.has_rotation) n.rotation=glm::normalize(glm::make_quat(node.rotation));
        if (node.has_scale) n.scale=glm::make_vec3(node.scale);
    }
    for (size_t i=0;i<data.skins_count;++i) {
        const auto& skin=data.skins[i];
        expect(skin.joints_count>0 && skin.joints_count<=64,"skin needs 1..64 joints");
        auto& rig=model.skins.emplace_back();
        for (size_t j=0;j<skin.joints_count;++j) {
            rig.nodes.push_back(cgltf_node_index(&data,skin.joints[j]));
            auto& bind=rig.inverseBind.emplace_back(1.f);
            if (skin.inverse_bind_matrices)
                expect(cgltf_accessor_read_float(skin.inverse_bind_matrices,j,glm::value_ptr(bind),16),"bad inverse bind");
        }
    }
    for (size_t i=0;i<data.animations_count;++i) {
        const auto& a=data.animations[i];
        auto& clip=model.clips[a.name?std::string(a.name):std::to_string(i)];
        for (size_t j=0;j<a.channels_count;++j) {
            const auto& ch=a.channels[j];
            if (!ch.target_node || ch.target_path==cgltf_animation_path_type_weights) continue;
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
}
bool selected(const cgltf_data& data,const cgltf_node& node) {
    if (!data.scenes_count) return true;
    const auto* scene=data.scene?data.scene:&data.scenes[0];
    const auto* top=&node;
    while (top->parent) top=top->parent;
    for (size_t i=0;i<scene->nodes_count;++i) if (scene->nodes[i]==top) return true;
    return false;
}
} // namespace

Model Model::load(Assets& assets,Textures& textures,const std::string& name) {
    if (name.starts_with("@")) return Model::primitive(name);
    try {
        const auto data=open(assets,name);
        Model model;
        loadRig(model,*data);
        model.bindPose=model.evaluate({});
        for (size_t i=0;i<data->nodes_count;++i) {
            const auto& node=data->nodes[i];
            if (!node.mesh || !selected(*data,node)) continue;
            for (size_t j=0;j<node.mesh->primitives_count;++j) {
                const auto& p=node.mesh->primitives[j];
                auto& dst=model.geometry.emplace_back();
                dst.node=int(i);
                if (node.skin) dst.skin=int(cgltf_skin_index(data.get(),node.skin));
                dst.material=material(textures,*data,p.material,name);
                loadGeometry(dst,p,node.skin?node.skin->joints_count:0);
            }
        }
        expect(!model.geometry.empty(),"no renderable nodes");
        return model;
    } catch (const std::exception& e) { throw std::runtime_error(name+": "+e.what()); }
}
} // namespace ifscape::render
