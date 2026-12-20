#pragma once
#include "assets/assets.hpp"
#include "hierarchy.hpp"
#include <glm/gtc/quaternion.hpp>

namespace ifscape::animation {
// One std140 mat4 per joint fits in the 16 KiB ES 3.0 uniform block minimum.
inline constexpr size_t maxSkinJoints = 256;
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
// Only mesh nodes with morph targets have slots. Packing weights into
// one array keeps the common skeletal Node and its per-pose copy unchanged.
struct MorphSlot {
    size_t node{}, offset{};
    std::string name;
    std::vector<std::string> targets;
};
struct MorphTrack {
    size_t node{},offset{},count{};
    Track::Curve curve{};
    std::vector<float> times,values;
    void sample(float time,std::span<float> out) const;
};
struct RootCurve;
struct Clip {
    std::vector<Track> tracks;
    float duration{};
    std::vector<MorphTrack> morphs;
    std::shared_ptr<const RootCurve> root;
};
struct Pose {
    std::vector<Mat4> matrices;
    std::vector<std::vector<Mat4>> palettes;
    std::vector<float> morphs;
};
struct LocalPose {
    std::vector<Node> nodes;
    std::vector<float> morphs;
    void blend(const LocalPose& target, float weight);
};
struct PoseTransition;
struct Rig {
    std::vector<Node> nodes;
    Hierarchy hierarchy;
    std::vector<Skin> skins;
    std::map<std::string,Clip> clips;
    std::map<std::string,size_t,std::less<>> nodeNames;
    std::vector<MorphSlot> morphSlots;
    std::vector<float> morphDefaults;
    size_t morphIndex(std::string_view node,std::string_view target) const;
    const MorphSlot& morphSlot(size_t node) const;
    Pose bindPose;
    LocalPose sample(const std::string& model, const std::string& name, float time, bool loop) const;
    LocalPose basePose(const Mesh& mesh, bool lod = false) const;
    Pose evaluate(const Mesh& mesh, bool lod = false) const;
    void constrain(const Mesh& mesh,Pose& pose,const Hierarchy& order) const;
    static Rig load(Assets& assets,const std::string& file);
};

// Independent of a GPU or rendered frame. Multiple attachment queries in the
// same pose share one hierarchy traversal, even during a headless replay.
class Sockets {
public:
    const Rig& rig(Assets& assets,const std::string& file);
    Mat4 sample(Assets& assets,const World& world,const std::string& entity,std::string_view node);
    float morph(Assets& assets,const Mesh& mesh,std::string_view node,std::string_view target);
private:
    const Pose& pose(const Rig& rig,const Mesh& mesh);
    struct Sample {
        const Rig* rig{};
        std::string clip,blend;
        float time{},blendTime{},weight{};
        bool loop{},blendLoop{};
        std::vector<AnimationLayer3D> layers;
        std::vector<PoseConstraint3D> constraints;
        std::vector<MorphWeight3D> morphs;
        std::shared_ptr<const PoseTransition> transition;
        Pose pose;
    };
    std::map<std::string,Rig> rigs_;
    Sample last_;
};
} // namespace ifscape::animation
