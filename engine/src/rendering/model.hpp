#pragma once
#include "gl.hpp"
#include "mesh_source.hpp"

namespace ifscape::render {
using Material = SurfaceMaps<const Texture*>;
struct Primitive : MeshPart {
    VertexArray vao;
    Buffer vertexBuffer, indexBuffer;
    Material material;
    unsigned drawOrder{};
    void attributes() const;
    void upload(std::span<const MeshVertex> vertices,std::span<const uint32_t> indices);
};

struct Model : animation::Rig {
    std::vector<Primitive> geometry;
    static Model load(Assets& assets,Textures& textures,const std::string& name);
};
} // namespace ifscape::render
