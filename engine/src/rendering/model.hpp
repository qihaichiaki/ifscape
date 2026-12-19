#pragma once
#include "gl.hpp"
#include "animation/rig.hpp"

namespace ifscape::render {
struct Material {
    std::string name;
    Material3D surface;
    const Texture* base{};
    const Texture* metalRough{};
    const Texture* glow{};
    const Texture* normal{};
    const Texture* occlusion{};
    Vec4 factor{1};
    Vec3 emissive{0};
    float metallic=0, roughness=.85f, cutoff=0;
    float normalScale=1, occlusionStrength=1;
    bool doubleSided=false, blend=false, unlit=false;
};
struct MeshVertex {
    Vec3 position{0}, normal{0,1,0};
    Vec2 uv{0};
    Vec4 color{1}, joints{0}, weights{1,0,0,0};
    Vec4 tangent{0}; // w=0 asks for a derivative frame
};
struct Box {
    Vec3 center{0}, half{0};
    float radius() const { return glm::length(half); }
};
struct Primitive {
    VertexArray vao;
    Buffer vertexBuffer, indexBuffer;
    Material material;
    int count{}, node{}, skin=-1;
    unsigned drawOrder{};
    Box box;
    struct Influence { size_t joint; Box box; };
    std::vector<Influence> influences;
    Box posedBox(std::span<const Mat4> palette) const;
    size_t bytes{};
    void upload(std::span<const MeshVertex> vertices,std::span<const uint32_t> indices);
};

using animation::Pose;
struct Model : animation::Rig {
    std::vector<Primitive> geometry;
    static Model primitive(const std::string& name);
    static Model load(Assets& assets,Textures& textures,const std::string& name);
};
} // namespace ifscape::render
