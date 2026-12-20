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
    // Zero frequency is an ordinary glTF material. Authored terrain uses
    // up to four periodic surfaces plus one non-repeating control texture.
    Vec4 groundScale{0}, groundExtent{0};
    float groundHeightBlend{};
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
    Box expandedBy(const Box& delta) const { return {center+delta.center,half+delta.half}; }
};
struct MorphGeometry {
    struct Channel {
        int field{};
        std::vector<float> delta;
        std::vector<uint32_t> sparse;
    };
    struct Target { Box offset; std::vector<Channel> channels; };
    size_t first{};
    std::vector<Target> targets;
    std::array<int,3> column{-1,-1,-1};
    int stride{};
    std::vector<float> base;
    bool flatNormals=false;
    void bake(std::span<const float> weights,std::vector<float>& out) const;
    size_t bytes() const;
};
struct Primitive {
    VertexArray vao;
    Buffer vertexBuffer, indexBuffer;
    Material material;
    int count{}, node{}, skin=-1;
    bool terrainTarget{};
#ifdef IFSCAPE_DEV
    std::string nodeSelector;
#endif
    unsigned drawOrder{};
    Box box;
    struct Influence { size_t joint; Box box; };
    std::vector<Influence> influences;
    std::unique_ptr<MorphGeometry> morph;
    Box posedBox(std::span<const Mat4> palette,const Box* offset=nullptr) const;
    void attributes() const;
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
