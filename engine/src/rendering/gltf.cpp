#include "mesh_source.hpp"
#include "animation/document.hpp"
#include "scene/components.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <stdexcept>

namespace ifscape::render {
namespace {
void expect(bool ok,const std::string& error) {
    if (!ok) throw std::runtime_error(error);
}
using animation::normalized;
ImageSource loadImage(const cgltf_data& data, const cgltf_texture_view& view, const std::string& path) {
    if (!view.texture)
        return {};
    const auto* image=view.texture->image;
    expect(image!=nullptr && view.texcoord==0,"expected PNG/JPEG at TEXCOORD_0");
    const auto key=path+"#"+std::to_string(cgltf_image_index(&data,image));
    if (image->buffer_view) {
        const auto* v=image->buffer_view;
        return {key, {cgltf_buffer_view_data(v), v->size}};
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
        return {key, {static_cast<const uint8_t*>(bytes), n}, std::shared_ptr<void>(bytes, std::free)};
    }
    uri.resize(cgltf_decode_uri(uri.data()));
    const auto folder=path.substr(0,path.find_last_of('/')+1);
    return {normalized(folder + uri)};
}
void readGround(Surface& mat, const Json& spec) {
    const auto number = [](const Json& value, double low, double high) {
        expect(value.is_number(), "ground parameter must be numeric");
        const double x = value.get<double>();
        expect(x >= low && x <= high, "ground parameter outside supported range");
        return float(x);
    };
    const auto& tiles = spec.at("tiles");
    const auto& corner = spec.at("corner");
    const auto& span = spec.at("span");
    expect(tiles.is_array() && !tiles.empty() && tiles.size() <= 4 && corner.is_array() && corner.size() == 2 &&
               span.is_array() && span.size() == 2,
           "invalid ground layer count or bounds");
    for (int i = 0; i < int(tiles.size()); ++i)
        mat.groundScale[i] = 1.f / number(tiles[i], .025, 10000);
    for (int i = 0; i < 2; ++i) {
        mat.groundExtent[i] = number(corner[i], -100000, 100000);
        mat.groundExtent[i + 2] = number(span[i], .001, 100000);
    }
    mat.groundHeightBlend = number(spec.at("heightBlend"), 0, 1);
}
MaterialSource material(const cgltf_data& data, const cgltf_material* src, const std::string& file) {
    MaterialSource out;
    if (!src) return out;
    if (src->name) out.name=src->name;
    if (src->extras.data) {
        const auto extras=Json::parse(src->extras.data);
        if (extras.contains("ifscapeGround"))
            readGround(out, extras.at("ifscapeGround"));
        if (extras.contains("ifscape")) {
            auto& s=out.surface;
            scene::patch(s,extras.at("ifscape"));
            for (const auto* path : s.textures())
                expect(path->empty(), "use glTF texture slots for embedded materials");
        }
    }
    const auto& p=src->pbr_metallic_roughness;
    out.base = loadImage(data, p.base_color_texture, file);
    out.metalRough = loadImage(data, p.metallic_roughness_texture, file);
    out.glow = loadImage(data, src->emissive_texture, file);
    out.normal = loadImage(data, src->normal_texture, file);
    out.occlusion = loadImage(data, src->occlusion_texture, file);
    const auto unit = [](float f) { return f >= 0 && f <= 1; };
    if (src->has_clearcoat) {
        const auto& coat = src->clearcoat;
        out.clearcoat = coat.clearcoat_factor;
        out.clearcoatRoughness = coat.clearcoat_roughness_factor;
        out.clearcoatNormalScale = coat.clearcoat_normal_texture.texture ? coat.clearcoat_normal_texture.scale : 1.f;
        expect(unit(out.clearcoat) && unit(out.clearcoatRoughness) && std::isfinite(out.clearcoatNormalScale),
               "invalid KHR_materials_clearcoat");
        out.coatWeight = loadImage(data, coat.clearcoat_texture, file);
        out.coatRoughness = loadImage(data, coat.clearcoat_roughness_texture, file);
        out.coatNormal = loadImage(data, coat.clearcoat_normal_texture, file);
    }
    if (src->has_sheen) {
        const auto& sheen = src->sheen;
        out.sheenColor = glm::make_vec3(sheen.sheen_color_factor);
        out.sheenRoughness = sheen.sheen_roughness_factor;
        expect(unit(out.sheenColor.r) && unit(out.sheenColor.g) && unit(out.sheenColor.b) && unit(out.sheenRoughness) &&
                   !src->has_pbr_specular_glossiness && !src->unlit,
               "invalid KHR_materials_sheen");
        out.fiberColor = loadImage(data, sheen.sheen_color_texture, file);
        out.fiberRoughness = loadImage(data, sheen.sheen_roughness_texture, file);
    }
    if (src->has_anisotropy) {
        out.anisotropy = src->anisotropy.anisotropy_strength;
        out.anisotropyRotation = src->anisotropy.anisotropy_rotation;
        expect(unit(out.anisotropy) && std::isfinite(out.anisotropyRotation), "invalid KHR_materials_anisotropy");
        out.brush = loadImage(data, src->anisotropy.anisotropy_texture, file);
    }
    if (src->has_ior) {
        out.ior = src->ior.ior;
        expect((out.ior == 0 || out.ior >= 1) && std::isfinite(out.ior), "invalid KHR_materials_ior");
    }
    if (src->has_transmission) {
        out.refraction = src->transmission.transmission_factor;
        expect(unit(out.refraction) && !src->unlit && !src->has_pbr_specular_glossiness,
               "invalid KHR_materials_transmission");
        out.refractWeight = loadImage(data, src->transmission.transmission_texture, file);
    }
    if (src->has_volume) {
        const auto& volume = src->volume;
        out.thickness = volume.thickness_factor;
        out.attenuationColor = glm::make_vec3(volume.attenuation_color);
        out.attenuationDistance = volume.attenuation_distance;
        expect(!src->unlit && !src->has_pbr_specular_glossiness && unit(out.attenuationColor.r) &&
                   unit(out.attenuationColor.g) && unit(out.attenuationColor.b) && std::isfinite(out.thickness) &&
                   out.thickness >= 0 && std::isfinite(out.attenuationDistance) && out.attenuationDistance > 0,
               "invalid KHR_materials_volume");
        // cgltf represents the glTF default (infinity) with FLT_MAX.
        if (out.attenuationDistance == std::numeric_limits<float>::max())
            out.attenuationDistance = 0;
    }
    if (out.groundScale.x > 0)
        expect(out.base && out.metalRough && out.normal && out.occlusion, "ground material requires all four maps");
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
void loadGeometry(MeshPart&& dst, MaterialSource&& mat, const cgltf_primitive& primitive, size_t joints,
                  const animation::Rig& model, const MeshSink& sink, std::span<const uint8_t> clusters) {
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
        animation::unpackFloats(*accessor,data);
        for (size_t i=0;i<vertices.size();++i)
            std::copy_n(data.data()+i*dim,dim,glm::value_ptr(vertices[i].*field));
    };
    fill(cgltf_attribute_type_position,&MeshVertex::position,3,3);
    fill(cgltf_attribute_type_normal,&MeshVertex::normal,3,3);
    fill(cgltf_attribute_type_tangent,&MeshVertex::tangent,4,4);
    fill(cgltf_attribute_type_color,&MeshVertex::color,3,4);
    fill(cgltf_attribute_type_texcoord,&MeshVertex::uv,2,2);
    for (size_t k = 0; k < primitive.attributes_count; ++k) {
        const auto& attribute = primitive.attributes[k];
        if (!attribute.name || std::string_view(attribute.name) != "_IFSCAPE_LOD")
            continue;
        const auto* target = attribute.data;
        expect(!joints && !primitive.targets_count && !dst.terrainTarget && mat.groundScale.x > 0 && target &&
                   target->count == vertices.size() && target->type == cgltf_type_vec4,
               "invalid terrain target, expected one height and normal per rigid vertex");
        std::vector<float> values(4 * vertices.size());
        animation::unpackFloats(*target, values);
        for (size_t i = 0; i < vertices.size(); ++i) {
            // Static terrain reuses the joint slot, preserving the vertex
            // layout and requiring no additional VAO attributes.
            auto& lod = vertices[i].joints;
            lod = glm::make_vec4(values.data() + 4 * i);
            expect(std::abs(lod.x) <= 100000 && std::abs(lod.y) <= 1.001f && lod.z > 0 && lod.z <= 1.001f &&
                       std::abs(lod.w) <= 1.001f,
                   "invalid ground height or normal");
        }
        dst.terrainTarget = true;
    }
    if (joints) {
        expect(attribute(cgltf_attribute_type_joints) && attribute(cgltf_attribute_type_weights),"missing skin attributes");
        fill(cgltf_attribute_type_joints,&MeshVertex::joints,4,4);
        fill(cgltf_attribute_type_weights,&MeshVertex::weights,4,4);
        for (auto& v:vertices) {
            const float sum=glm::dot(v.weights,Vec4(1));
            if (sum<=0 || !std::isfinite(sum) || glm::any(glm::lessThan(v.weights,Vec4(0))) ||
                v.joints!=glm::floor(v.joints) || glm::any(glm::greaterThanEqual(v.joints,Vec4(float(joints)))) ||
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
    std::vector<uint32_t> sourceRows;
    if (!attribute(cgltf_attribute_type_normal)) {
        if (primitive.targets_count) {
            // A morph without authored normals must remain flat, including
            // across indexed edges. Split corners only in this special case.
            if (index) {
                sourceRows=indices;
                std::vector<MeshVertex> split;
                split.reserve(indices.size());
                for (auto& i:indices) {
                    split.push_back(vertices[i]);
                    i=uint32_t(split.size()-1);
                }
                vertices.swap(split);
            }
            for (auto& v:vertices) v.tangent=Vec4(0);
        }
        for (auto& v:vertices) v.normal=Vec3(0);
        for (size_t i=0;i<indices.size();i+=3) {
            auto& a=vertices[indices[i]]; auto& b=vertices[indices[i+1]]; auto& c=vertices[indices[i+2]];
            const auto normal=glm::cross(b.position-a.position,c.position-a.position);
            a.normal+=normal; b.normal+=normal; c.normal+=normal;
        }
        for (auto& v:vertices) v.normal=glm::length(v.normal)>1e-8f?glm::normalize(v.normal):Vec3(0,1,0);
    }
    if (primitive.targets_count) loadMorph(dst,primitive,vertices,sourceRows);
    if (dst.morph)
        dst.morph->first = model.morphSlot(dst.node).offset;
    dst.measure(vertices, indices);
    sink(std::move(dst), std::move(mat), vertices, indices, clusters);
}

std::span<const uint8_t> clusterView(const cgltf_data& data, const cgltf_primitive& p) {
    if (!p.extras.data || !std::strstr(p.extras.data, "ifscapeClusters"))
        return {};
    const auto extra = Json::parse(p.extras.data);
    if (!extra.contains("ifscapeClusters"))
        return {};
    const auto& view = extra.at("ifscapeClusters");
    expect(view.is_number_unsigned() && view.get<uint64_t>() < data.buffer_views_count, "invalid GLB cluster view");
    const auto& v = data.buffer_views[view.get<size_t>()];
    const auto* bytes = cgltf_buffer_view_data(&v);
    expect(bytes && v.size && !v.stride && v.offset % 4 == 0 && !v.has_meshopt_compression,
           "invalid GLB cluster payload");
    return {bytes, v.size};
}

void decodeParts(const animation::Document& data, animation::Rig& model, const std::string& name,
                 const MeshSink& sink) {
    bool found = false;
    model.bindPose = model.evaluate({});
    for (size_t i = 0; i < data->nodes_count; ++i) {
        const auto& node = data->nodes[i];
        if (!node.mesh || model.parents[i] == -2)
            continue;
        for (size_t j = 0; j < node.mesh->primitives_count; ++j) {
            const auto& p = node.mesh->primitives[j];
            MeshPart dst;
            dst.node = int(i);
#ifdef IFSCAPE_DEV
                if (node.name && *node.name && *node.name != '#' && std::string_view(node.name) != "*" &&
                    !model.ambiguous.contains(model.nodeNames.at(node.name)))
                    dst.nodeSelector = node.name;
                else
                    dst.nodeSelector = "#" + std::to_string(i);
#endif
                if (node.skin) dst.skin=int(cgltf_skin_index(data.get(),node.skin));
                loadGeometry(std::move(dst), material(*data, p.material, name), p,
                             node.skin ? node.skin->joints_count : 0, model, sink, clusterView(*data, p));
                found = true;
        }
    }
        expect(found, "no renderable nodes");
}
} // namespace
void decodeModel(Assets& assets, const std::string& name, animation::Rig& model, const MeshSink& sink) {
    if (name.starts_with("@"))
        return decodePrimitive(name, model, sink);
    try {
        decodeParts(animation::openDocument(assets, name, &model), model, name, sink);
    } catch (const std::exception& e) {
        throw std::runtime_error(name + ": " + e.what());
    }
}
void decodeInlineModel(std::span<const uint8_t> bytes, const std::string& name, animation::Rig& model,
                       Assets::Names& files, const MeshSink& sink) {
    decodeParts(animation::readInlineDocument(bytes, name, model, files), model, name, sink);
}
} // namespace ifscape::render
