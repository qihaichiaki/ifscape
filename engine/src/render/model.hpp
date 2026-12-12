#pragma once
#include "gl.hpp"
#include <glm/gtc/quaternion.hpp>

namespace ifscape::render {
struct Material {
    const Texture* base{};
    const Texture* metalRough{};
    const Texture* glow{};
    Vec4 factor{1};
    Vec3 emissive{0};
    float metallic=0, roughness=.85f, cutoff=0;
    bool doubleSided=false, blend=false, unlit=false;
};
struct MeshVertex {
    Vec3 position{0}, normal{0,1,0};
    Vec2 uv{0};
    Vec4 color{1}, joints{0}, weights{1,0,0,0};
};
struct Primitive {
    VertexArray vao;
    Buffer vertexBuffer, indexBuffer;
    Material material;
    int count{}, node{}, skin=-1;
    Vec3 center{0};
    float radius{};
    size_t bytes{};
    void upload(std::span<const MeshVertex> vertices,std::span<const uint32_t> indices);
};

struct Node {
    int parent=-1;
    Mat4 matrix{1};
    bool baked=false;
    Vec3 translation{0}, scale{1};
    glm::quat rotation{1,0,0,0};
    Mat4 local() const;
};
struct Skin {
    std::vector<size_t> nodes;
    std::vector<Mat4> inverseBind;
};
struct Track {
    enum Channel { Translation, Rotation, Scale } channel{};
    enum Curve { Linear, Step, Cubic } curve{};
    size_t node{};
    std::vector<float> times;
    std::vector<Vec4> values;
    Vec4 sample(float time) const;
};
struct Clip { std::vector<Track> tracks; float duration{}; };
struct Pose {
    std::vector<Mat4> matrices;
    std::vector<std::vector<Mat4>> palettes;
};
struct Model {
    std::vector<Primitive> geometry;
    std::vector<Node> nodes;
    std::vector<Skin> skins;
    std::map<std::string,Clip> clips;
    Pose bindPose;
    Pose evaluate(const Mesh& mesh) const;
    static Model primitive(const std::string& name);
    static Model load(Assets& assets,Textures& textures,const std::string& name);
};
} // namespace ifscape::render
