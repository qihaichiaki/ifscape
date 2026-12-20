#pragma once
#include "model.hpp"

struct cgltf_primitive;

namespace ifscape::render {
void loadMorph(Primitive& dst,const cgltf_primitive& primitive,std::span<const MeshVertex> vertices,
               std::span<const uint32_t> sourceRows);

class MorphStreams {
    struct Stream {
        VertexArray vao;
        Buffer buffer;
    };
public:
    struct Binding {
        Box offset;
        std::span<const float> weights;
        std::unique_ptr<Stream> stream;
        bool drawn=false;
    };
    void clearFrame();
    void forget(const Primitive& primitive) { groups_.erase(&primitive); }
    Binding* request(const Primitive& primitive,const Pose& pose);
    void bind(const Primitive& primitive,Binding& binding);
    void stats(Json& result) const;
private:
    using Poses=std::map<std::vector<float>,Binding>;
    struct Group { Poses previous,current; };
    std::map<const Primitive*,Group> groups_;
    std::vector<float> scratch_;
    size_t uploads_{},bytes_{};
};
} // namespace ifscape::render
