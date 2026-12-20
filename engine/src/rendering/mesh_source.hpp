#pragma once
#include "animation/rig.hpp"
#include <functional>
struct cgltf_primitive;

namespace ifscape::render {
using animation::Pose;
struct Surface {
    std::string name;
    Material3D surface;
    Vec4 factor{1};
    Vec3 emissive{0};
    // Zero frequency is an ordinary glTF material. Authored terrain uses
    // up to four periodic surfaces plus one non-repeating control texture.
    Vec4 groundScale{0}, groundExtent{0};
    float groundHeightBlend{};
    float metallic = 0, roughness = .85f, cutoff = 0;
    float normalScale = 1, occlusionStrength = 1;
    float clearcoat = 0, clearcoatRoughness = 0, clearcoatNormalScale = 1;
    float anisotropy = 0, anisotropyRotation = 0, ior = 1.5f;
    Vec3 sheenColor{0};
    float sheenRoughness = 0;
    float refraction = 0, thickness = 0, attenuationDistance = 0;
    Vec3 attenuationColor{1};
    bool doubleSided = false, blend = false, unlit = false;
};

template <class T> struct SurfaceMaps : Surface {
    T base{};
    T metalRough{};
    T glow{};
    T normal{};
    T occlusion{};
    T coatWeight{}, coatRoughness{}, coatNormal{}, brush{};
    T refractWeight{};
    T fiberColor{}, fiberRoughness{};
};

// Views borrow the document for one submission. Only inline data URIs
// require separate storage. An empty key means an absent texture.
struct ImageSource {
    std::string key;
    std::span<const uint8_t> encoded{};
    std::shared_ptr<void> storage{};
    explicit operator bool() const { return !key.empty(); }
};
using MaterialSource = SurfaceMaps<ImageSource>;
struct MeshVertex {
    Vec3 position{0}, normal{0, 1, 0};
    Vec2 uv{0};
    Vec4 color{1}, joints{0}, weights{1, 0, 0, 0};
    Vec4 tangent{0}; // w=0 asks for a derivative frame
};
struct Box {
    Vec3 center{0}, half{0};
    float radius() const { return glm::length(half); }
    Box expandedBy(const Box& delta) const { return {center + delta.center, half + delta.half}; }
};
struct MorphGeometry {
    struct Channel {
        int field{};
        std::vector<float> delta;
        std::vector<uint32_t> sparse;
    };
    struct Target {
        Box offset;
        std::vector<Channel> channels;
    };
    size_t first{};
    std::vector<Target> targets;
    std::array<int, 3> column{-1, -1, -1};
    int stride{};
    std::vector<float> base;
    bool flatNormals = false;
    void bake(std::span<const float> weights, std::vector<float>& out) const;
    size_t bytes() const;
};
struct MeshPart {
    int count{}, node{}, skin = -1;
    bool terrainTarget{};
#ifdef IFSCAPE_DEV
    std::string nodeSelector;
#endif
    Box box;
    struct Influence {
        size_t joint;
        Box box;
    };
    std::vector<Influence> influences;
    std::unique_ptr<MorphGeometry> morph;
    Box posedBox(std::span<const Mat4> palette, const Box* offset = nullptr) const;

    size_t bytes{};
    void measure(std::span<const MeshVertex>, std::span<const uint32_t>);
};

// A consumer can retain the rig and bounds without keeping a full CPU
// copy of a model. Vertex, index and image spans expire on return.
using MeshSink = std::function<void(MeshPart&&, MaterialSource&&, std::span<const MeshVertex>,
                                    std::span<const uint32_t>, std::span<const uint8_t> clusters)>;
void decodeModel(Assets&, const std::string&, animation::Rig&, const MeshSink&);
void decodeInlineModel(std::span<const uint8_t>, const std::string&, animation::Rig&, Assets::Names&, const MeshSink&);
void decodePrimitive(const std::string&, animation::Rig&, const MeshSink&);
void loadMorph(MeshPart& dst, const cgltf_primitive& primitive, std::span<const MeshVertex> vertices,
               std::span<const uint32_t> sourceRows);
} // namespace ifscape::render
