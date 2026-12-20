#include "morph.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>
namespace ifscape::render {
namespace {
constexpr GLuint locations[]={0,1,6};
constexpr int widths[]={3,3,4};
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
            if (it->first->morph)
                reusable = std::max(reusable, it->first->morph->base.size());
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

MorphStreams::Binding* MorphStreams::deform(const Primitive& p, std::span<const float> data, Box box) {
    auto& pending = groups_[&p].current;
    auto& entry = pending[{float(pending.size())}];
    entry.external = data;
    entry.offset = {box.center - p.box.center, box.half - p.box.half};
    return &entry;
}
void MorphStreams::bind(const Primitive& primitive,Binding& binding) {
    if (!binding.stream) {
        // All passes use this stream. Wait until a frustum actually needs
        // the shape, then recycle an unmatched pose from the previous frame.
        auto& previous=groups_.at(&primitive).previous;
        const auto columns = primitive.morph ? primitive.morph->column : std::array<int, 3>{0, 3, 6};
        const int stride = primitive.morph ? primitive.morph->stride : 10;
        if (previous.empty()) {
            binding.stream=std::make_unique<Stream>();
            glBindVertexArray(binding.stream->vao.id());
            glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,primitive.indexBuffer.id());
            glBindBuffer(GL_ARRAY_BUFFER,primitive.vertexBuffer.id());
            primitive.attributes();
            glBindBuffer(GL_ARRAY_BUFFER,binding.stream->buffer.id());
            for (int i = 0; i < 3; ++i)
                if (columns[i] >= 0)
                    glVertexAttribPointer(locations[i], widths[i], GL_FLOAT, GL_FALSE, GLsizei(stride * sizeof(float)),
                                          reinterpret_cast<void*>(columns[i] * sizeof(float)));
        } else {
            binding.stream=std::move(previous.begin()->second.stream);
            previous.erase(previous.begin());
            glBindBuffer(GL_ARRAY_BUFFER,binding.stream->buffer.id());
        }
        auto values = binding.external;
        if (primitive.morph) {
            primitive.morph->bake(binding.weights, scratch_);
            values = scratch_;
        }
        const auto size = values.size_bytes();
        glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(size), values.data(), GL_STREAM_DRAW);
        ++uploads_;
        bytes_+=size;
    }
    binding.drawn=true;
    glBindVertexArray(binding.stream->vao.id());
}

void MorphStreams::stats(Json& result) const {
    size_t gpu=0,streams=0;
    for (const auto& [primitive,group]:groups_) {
        for (const auto* poses:{&group.previous,&group.current})
            for (const auto& [weights,binding]:*poses) if (binding.stream) {
                ++streams;
                gpu += primitive->morph ? primitive->morph->base.size() * sizeof(float) : binding.external.size_bytes();
            }
    }
    result["morphStreamBytes"]=gpu;
    result["morphStreams"]=streams;
    result["morphUploadBytes"]=bytes_;
    result["morphUploads"]=uploads_;
    result["morphScratchBytes"]=scratch_.capacity()*sizeof(float);
}
} // namespace ifscape::render
