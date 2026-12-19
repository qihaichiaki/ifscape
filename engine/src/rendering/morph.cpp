#include "morph.hpp"
#include "animation/document.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace ifscape::render {
namespace {
enum Field { Position,Normal,Tangent };
constexpr GLuint locations[]={0,1,6};
constexpr int widths[]={3,3,4};

int fieldOf(cgltf_attribute_type type) {
    if (type==cgltf_attribute_type_position) return Position;
    if (type==cgltf_attribute_type_normal) return Normal;
    if (type==cgltf_attribute_type_tangent) return Tangent;
    throw std::runtime_error("morph deltas require POSITION, NORMAL or TANGENT");
}

void readChannel(MorphGeometry::Target& target,int field,const cgltf_accessor& data,
                 size_t count,std::span<const uint32_t> sourceRows) {
    if (data.type!=cgltf_type_vec3 || data.component_type!=cgltf_component_type_r_32f || data.normalized ||
        (sourceRows.empty() && data.count!=count)) throw std::runtime_error("morph deltas need one float VEC3 per vertex");
    std::vector<float> values(3*data.count);
    animation::unpackFloats(data,values);
    if (!sourceRows.empty()) {
        std::vector<float> split(3*count);
        for (size_t i=0;i<count;++i) {
            if (sourceRows[i]>=data.count) throw std::runtime_error("morph delta outside accessor");
            std::copy_n(values.data()+3*size_t(sourceRows[i]),3,split.data()+3*i);
        }
        values.swap(split);
    }
    size_t changed=0;
    Vec3 lo(std::numeric_limits<float>::max()),hi(-lo);
    for (size_t i=0;i<count;++i) {
        const auto d=glm::make_vec3(values.data()+3*i);
        if (d!=Vec3(0)) ++changed;
        if (field==Position) {
            lo=glm::min(lo,d);
            hi=glm::max(hi,d);
        }
    }
    if (!changed) return;
    if (field==Position) target.offset={.5f*lo+.5f*hi,.5f*hi-.5f*lo};
    auto& channel=target.channels.emplace_back();
    channel.field=field;
    // Local expressions usually affect very few vertices. Store a sparse
    // index only while it saves space versus dense triples.
    if (changed*4>=count*3) {
        channel.delta=std::move(values);
        return;
    }
    channel.sparse.reserve(changed);
    channel.delta.reserve(changed*3);
    for (size_t i=0;i<count;++i) {
        const auto d=values.data()+3*i;
        if (d[0]==0 && d[1]==0 && d[2]==0) continue;
        channel.sparse.push_back(uint32_t(i));
        channel.delta.insert(channel.delta.end(),d,d+3);
    }
}

void write3(float* dst,Vec3 v) { dst[0]=v.x; dst[1]=v.y; dst[2]=v.z; }
} // namespace

void loadMorph(Primitive& dst,const cgltf_primitive& primitive,std::span<const MeshVertex> vertices,
               std::span<const uint32_t> sourceRows) {
    MorphGeometry shape;
    shape.flatNormals=!cgltf_find_accessor(&primitive,cgltf_attribute_type_normal,0);
    shape.targets.resize(primitive.targets_count);
    std::array<bool,3> changed{};
    for (size_t i=0;i<primitive.targets_count;++i) {
        const auto& t=primitive.targets[i];
        std::array<bool,3> seen{};
        for (size_t j=0;j<t.attributes_count;++j) {
            const auto& attr=t.attributes[j];
            const auto field=fieldOf(attr.type);
            if (seen[field] || attr.index!=0 || !cgltf_find_accessor(&primitive,attr.type,0))
                throw std::runtime_error("duplicate morph attribute or missing base attribute");
            seen[field]=true;
            if (!(shape.flatNormals && field==Tangent))
                readChannel(shape.targets[i],field,*attr.data,vertices.size(),sourceRows);
        }
        for (const auto& channel:shape.targets[i].channels) changed[channel.field]=true;
    }
    if (changed[Position] && shape.flatNormals) changed[Normal]=true;
    for (int i=0;i<3;++i) if (changed[i]) {
        shape.column[i]=shape.stride;
        shape.stride+=widths[i];
    }
    if (!shape.stride) return;
    shape.base.reserve(vertices.size()*shape.stride);
    for (const auto& v:vertices) {
        const float* fields[]={glm::value_ptr(v.position),glm::value_ptr(v.normal),glm::value_ptr(v.tangent)};
        for (int i=0;i<3;++i) if (changed[i])
            shape.base.insert(shape.base.end(),fields[i],fields[i]+widths[i]);
    }
    dst.morph=std::make_unique<MorphGeometry>(std::move(shape));
}

size_t MorphGeometry::bytes() const {
    auto size=base.capacity()*sizeof(float);
    for (const auto& t:targets) for (const auto& c:t.channels)
        size+=c.delta.capacity()*sizeof(float)+c.sparse.capacity()*sizeof(uint32_t);
    return size;
}

void MorphGeometry::bake(std::span<const float> weights,std::vector<float>& out) const {
    out.assign(base.begin(),base.end());
    for (size_t i=0;i<targets.size();++i) {
        const auto w=weights[i];
        if (w==0.f) continue;
        for (const auto& channel:targets[i].channels) {
            float* dst=out.data()+column[channel.field];
            const float* delta=channel.delta.data();
            const auto n=channel.delta.size()/3;
            for (size_t j=0;j<n;++j,delta+=3) {
                float* v=dst+stride*(channel.sparse.empty()?j:channel.sparse[j]);
                v[0]+=delta[0]*w;
                v[1]+=delta[1]*w;
                v[2]+=delta[2]*w;
            }
        }
    }
    if (flatNormals) {
        for (size_t i=0;i<out.size();i+=3*stride) {
            auto* corner=out.data()+i;
            const Vec3 a=glm::make_vec3(corner+column[Position]);
            const Vec3 b=glm::make_vec3(corner+stride+column[Position]);
            const Vec3 c=glm::make_vec3(corner+2*stride+column[Position]);
            const auto normal=glm::cross(b-a,c-a);
            for (int j=0;j<3;++j) write3(corner+j*stride+column[Normal],normal);
        }
    }
    // Preserve tangent handedness (the fourth component). Fall back to
    // the bind direction if two opposing shapes cancel one another.
    for (int field:{Normal,Tangent}) if (column[field]>=0)
        for (size_t j=column[field];j<out.size();j+=stride) {
            auto* v=out.data()+j;
            const float length=glm::length(glm::make_vec3(v));
            if (length>1e-8f && std::isfinite(length)) write3(v,glm::make_vec3(v)/length);
            else std::copy_n(base.data()+j,3,v);
        }
}

void MorphStreams::clearFrame() {
    bytes_=uploads_=0;
    size_t reusable=0;
    for (auto it=groups_.begin();it!=groups_.end();) {
        auto& group=it->second;
        group.previous.clear();
        group.previous.swap(group.current);
        std::erase_if(group.previous,[](const auto& entry){return !entry.second.drawn;});
        if (group.previous.empty()) it=groups_.erase(it);
        else {
            reusable=std::max(reusable,it->first->morph->base.size());
            ++it;
        }
    }
    if (scratch_.capacity()>2*reusable) std::vector<float>().swap(scratch_);
}

MorphStreams::Binding* MorphStreams::request(const Primitive& primitive,const Pose& pose) {
    const auto& shape=*primitive.morph;
    const auto weights=std::span(pose.morphs).subspan(shape.first,shape.targets.size());
    bool moving=false;
    for (size_t i=0;i<weights.size();++i)
        if (weights[i]!=0.f && !shape.targets[i].channels.empty()) { moving=true; break; }
    if (!moving) return nullptr;
    auto& group=groups_[&primitive];
    std::vector<float> key(weights.begin(),weights.end());
    for (size_t i=0;i<key.size();++i)
        if (shape.targets[i].channels.empty()) key[i]=0.f;
    auto [it,inserted]=group.current.try_emplace(std::move(key));
    auto& binding=it->second;
    if (inserted) {
        binding.weights=it->first;
        if (auto previous=group.previous.find(it->first);previous!=group.previous.end()) {
            binding.stream=std::move(previous->second.stream);
            group.previous.erase(previous);
        }
        // The sum of signed displacement intervals is conservative even
        // for extrapolation and negative weights, before or during skinning.
        auto& box=binding.offset;
        for (size_t i=0;i<weights.size();++i) {
            box.center+=shape.targets[i].offset.center*weights[i];
            box.half+=shape.targets[i].offset.half*std::abs(weights[i]);
        }
        for (int i=0;i<3;++i)
            if (!std::isfinite(std::abs(box.center[i])+box.half[i]))
                throw std::runtime_error("morph weights exceed the position range");
    }
    return &binding;
}

void MorphStreams::bind(const Primitive& primitive,Binding& binding) {
    if (!binding.stream) {
        // All passes use this stream. Wait until a frustum actually needs
        // the shape, then recycle an unmatched pose from the previous frame.
        auto& previous=groups_.at(&primitive).previous;
        const auto& shape=*primitive.morph;
        if (previous.empty()) {
            binding.stream=std::make_unique<Stream>();
            glBindVertexArray(binding.stream->vao.id());
            glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,primitive.indexBuffer.id());
            glBindBuffer(GL_ARRAY_BUFFER,primitive.vertexBuffer.id());
            primitive.attributes();
            glBindBuffer(GL_ARRAY_BUFFER,binding.stream->buffer.id());
            for (int i=0;i<3;++i) if (shape.column[i]>=0)
                glVertexAttribPointer(locations[i],widths[i],GL_FLOAT,GL_FALSE,GLsizei(shape.stride*sizeof(float)),
                                      reinterpret_cast<void*>(shape.column[i]*sizeof(float)));
        } else {
            binding.stream=std::move(previous.begin()->second.stream);
            previous.erase(previous.begin());
            glBindBuffer(GL_ARRAY_BUFFER,binding.stream->buffer.id());
        }
        shape.bake(binding.weights,scratch_);
        const auto size=scratch_.size()*sizeof(float);
        glBufferData(GL_ARRAY_BUFFER,GLsizeiptr(size),scratch_.data(),GL_STREAM_DRAW);
        ++uploads_;
        bytes_+=size;
    }
    binding.drawn=true;
    glBindVertexArray(binding.stream->vao.id());
}

void MorphStreams::stats(Json& result) const {
    size_t gpu=0,streams=0;
    for (const auto& [primitive,group]:groups_) {
        const auto size=primitive->morph->base.size()*sizeof(float);
        for (const auto* poses:{&group.previous,&group.current})
            for (const auto& [weights,binding]:*poses) if (binding.stream) {
                ++streams;
                gpu+=size;
            }
    }
    result["morphStreamBytes"]=gpu;
    result["morphStreams"]=streams;
    result["morphUploadBytes"]=bytes_;
    result["morphUploads"]=uploads_;
    result["morphScratchBytes"]=scratch_.capacity()*sizeof(float);
}
} // namespace ifscape::render
