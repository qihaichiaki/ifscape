#pragma once
#include "assets/assets.hpp"
#include "hierarchy.hpp"
#include <glm/gtc/quaternion.hpp>

namespace ifscape::animation {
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
struct Rig {
    std::vector<Node> nodes;
    Hierarchy hierarchy;
    std::vector<Skin> skins;
    std::map<std::string,Clip> clips;
    std::map<std::string,size_t,std::less<>> nodeNames;
    Pose bindPose;
    Pose evaluate(const Mesh& mesh) const;
    void constrain(const Mesh& mesh,Pose& pose,const Hierarchy& order) const;
    static Rig load(Assets& assets,const std::string& file);
};

// Independent of a GPU or rendered frame. Multiple attachment queries in the
// same pose share one hierarchy traversal, even during a headless replay.
class Sockets {
public:
    const Rig& rig(Assets& assets,const std::string& file);
    Mat4 sample(Assets& assets,const World& world,const std::string& entity,std::string_view node);
private:
    struct Sample {
        const Rig* rig{};
        std::string clip,blend;
        float time{},blendTime{},weight{};
        bool loop{},blendLoop{};
        std::vector<AnimationLayer3D> layers;
        std::vector<PoseConstraint3D> constraints;
        Pose pose;
    };
    std::map<std::string,Rig> rigs_;
    Sample last_;
};
} // namespace ifscape::animation
