#include "document.hpp"
#include <algorithm>
#include <charconv>
#include <cmath>
#include <stdexcept>

namespace ifscape::animation {
namespace {
void expect(bool ok,const char* message) {
    if (!ok) throw std::runtime_error(message);
}

std::optional<size_t> explicitIndex(std::string_view key) {
    if (key.size()<2 || key.front()!='#') return {};
    size_t value{};
    const auto end=key.data()+key.size();
    const auto result=std::from_chars(key.data()+1,end,value);
    if (result.ec!=std::errc{} || result.ptr!=end) return {};
    return value;
}

bool normalizedWeight(const cgltf_accessor& a) {
    if (a.component_type==cgltf_component_type_r_32f) return !a.normalized;
    return a.normalized && (a.component_type==cgltf_component_type_r_8 ||
           a.component_type==cgltf_component_type_r_8u || a.component_type==cgltf_component_type_r_16 ||
           a.component_type==cgltf_component_type_r_16u);
}
} // namespace

void unpackFloats(const cgltf_accessor& accessor,std::span<float> out) {
    const size_t dim=cgltf_num_components(accessor.type);
    expect(dim && out.size()%dim==0 && out.size()/dim==accessor.count,"invalid attribute size");
    // A base accessor may be interleaved, but sparse replacements are
    // always tightly packed. The strides are independent.
    const auto read=[&](const cgltf_accessor& base) {
        expect(cgltf_accessor_unpack_floats(&base,out.data(),out.size())==out.size(),"invalid float data");
        expect(std::all_of(out.begin(),out.end(),[](float x){return std::isfinite(x);}),"non-finite attribute");
    };
    if (!accessor.is_sparse) return read(accessor);
    auto base=accessor;
    base.is_sparse=false;
    read(base);
    const auto& sparse=accessor.sparse;
    const auto packed=[](const cgltf_buffer_view* view) {
        return view && !view->stride && view->type==cgltf_buffer_view_type_invalid;
    };
    expect(sparse.count && sparse.count<=accessor.count && packed(sparse.indices_buffer_view) &&
           packed(sparse.values_buffer_view),"sparse replacements must be tightly packed with no buffer target");
    cgltf_accessor index{};
    index.type=cgltf_type_scalar;
    index.component_type=sparse.indices_component_type;
    index.buffer_view=sparse.indices_buffer_view;
    index.offset=sparse.indices_byte_offset;
    index.count=sparse.count;
    index.stride=cgltf_component_size(index.component_type);
    auto values=base;
    values.buffer_view=sparse.values_buffer_view;
    values.offset=sparse.values_byte_offset;
    values.count=sparse.count;
    values.stride=cgltf_component_size(values.component_type)*dim;
    size_t previous{};
    for (size_t i=0;i<sparse.count;++i) {
        const auto row=cgltf_accessor_read_index(&index,i);
        expect(row<accessor.count && (!i || row>previous),"sparse indices must be strictly increasing and in range");
        auto* dst=out.data()+row*dim;
        expect(cgltf_accessor_read_float(&values,i,dst,dim) &&
               std::all_of(dst,dst+dim,[](float x){return std::isfinite(x);}),"invalid sparse replacement");
        previous=row;
    }
}

void loadMorphSlot(Rig& rig,const cgltf_node& node,size_t index) {
    const auto& mesh=*node.mesh;
    const size_t count=mesh.primitives_count?mesh.primitives[0].targets_count:0;
    expect((!mesh.weights_count || mesh.weights_count==count) && (!node.weights_count || node.weights_count==count) &&
           (!mesh.target_names_count || mesh.target_names_count==count),"morph names or weights do not match target count");
    if (!count) return;
    auto& slot=rig.morphSlots.emplace_back();
    slot.node=index;
    slot.offset=rig.morphDefaults.size();
    if (node.name) slot.name=node.name;
    const auto* defaults=node.weights_count?node.weights:(mesh.weights_count?mesh.weights:nullptr);
    for (size_t i=0;i<count;++i) {
        slot.targets.emplace_back(mesh.target_names_count && mesh.target_names[i]?mesh.target_names[i]:"");
        const auto v=defaults?defaults[i]:0.f;
        expect(std::isfinite(v),"invalid default morph weight");
        rig.morphDefaults.push_back(v);
    }
}

const MorphSlot& Rig::morphSlot(size_t node) const {
    const auto it=std::lower_bound(morphSlots.begin(),morphSlots.end(),node,
                                   [](const auto& slot,size_t i){return slot.node<i;});
    if (it==morphSlots.end() || it->node!=node)
        throw std::invalid_argument("missing morph targets on node #"+std::to_string(node));
    return *it;
}

size_t Rig::morphIndex(std::string_view node,std::string_view target) const {
    const auto nodeIndex=explicitIndex(node),targetIndex=explicitIndex(target);
    const MorphSlot* match=nullptr;
    for (const auto& slot:morphSlots) {
        if (nodeIndex?slot.node!=*nodeIndex:slot.name!=node) continue;
        if (match) throw std::invalid_argument("ambiguous morph node "+std::string(node)+". Use #index");
        match=&slot;
    }
    if (!match || node.empty()) throw std::invalid_argument("unknown morph node "+std::string(node));
    std::optional<size_t> key;
    for (size_t i=0;i<match->targets.size();++i) {
        if (targetIndex?i!=*targetIndex:match->targets[i]!=target) continue;
        if (key) throw std::invalid_argument("ambiguous morph target "+std::string(target)+". Use #index");
        key=match->offset+i;
    }
    if (!key || target.empty())
        throw std::invalid_argument("unknown morph target "+std::string(target)+" on "+std::string(node));
    return *key;
}

void loadMorphTrack(Rig& rig,Clip& clip,const cgltf_animation_channel& channel,size_t node) {
    const auto& slot=rig.morphSlot(node);
    const auto& sampler=*channel.sampler;
    const auto& input=*sampler.input;
    const auto& output=*sampler.output;
    expect(input.type==cgltf_type_scalar && input.component_type==cgltf_component_type_r_32f &&
           input.count && output.type==cgltf_type_scalar && normalizedWeight(output),"invalid morph sampler");
    expect(std::none_of(clip.morphs.begin(),clip.morphs.end(),[&](const auto& t){return t.node==node;}),
           "duplicate morph channel");
    auto& t=clip.morphs.emplace_back();
    t.node=node;
    t.count=slot.targets.size();
    t.offset=slot.offset;
    t.curve=sampler.interpolation==cgltf_interpolation_type_step?Track::Step:
            sampler.interpolation==cgltf_interpolation_type_cubic_spline?Track::Cubic:Track::Linear;
    const size_t factor=t.curve==Track::Cubic?3:1;
    expect(output.count%t.count==0 && output.count/t.count%factor==0 &&
           output.count/t.count/factor==input.count,"wrong number of morph weights");
    t.times.resize(input.count);
    t.values.resize(output.count);
    unpackFloats(input,t.times);
    unpackFloats(output,t.values);
    // Signed normalized -128 and -32768 both encode exactly -1 in glTF.
    if (output.normalized) for (float& value:t.values) value=std::max(-1.f,value);
    expect(t.times.front()>=0 && std::adjacent_find(t.times.begin(),t.times.end(),std::greater_equal<float>())==t.times.end(),
           "morph key times must increase strictly");
    clip.duration=std::max(clip.duration,t.times.back());
}

void MorphTrack::sample(float time,std::span<float> out) const {
    // Each cubic key is [all incoming tangents, all weights, all outgoing
    // tangents]. glTF tangents are derivatives with respect to seconds.
    auto result=out.subspan(offset,count);
    const auto next=std::upper_bound(times.begin(),times.end(),time);
    const auto k=next==times.begin()?size_t{0}:size_t(next-times.begin()-1);
    const auto a=(curve==Track::Cubic?3*k+1:k)*count;
    if (curve==Track::Step || next==times.end() || next==times.begin()) {
        std::copy_n(values.data()+a,count,result.begin());
        return;
    }
    const auto seconds=times[k+1]-times[k];
    const auto t=(time-times[k])/seconds;
    if (curve==Track::Linear) {
        for (size_t j=0;j<count;++j) result[j]=glm::mix(values[a+j],values[a+count+j],t);
    } else {
        const float s=t*t*(3.f-2.f*t);
        for (size_t j=0;j<count;++j)
            result[j]=glm::mix(values[a+j],values[a+3*count+j],s)+seconds*t*(1.f-t)*
                      ((1.f-t)*values[a+count+j]-t*values[a+2*count+j]);
    }
}
} // namespace ifscape::animation
