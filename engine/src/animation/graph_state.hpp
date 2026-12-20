#pragma once
#include <ifscape/animation_graph3d.hpp>
#include "rig.hpp"

namespace ifscape::animation {
struct MatchPlayback;
// Only interrupted fades need a snapshot. Capture local joints and morphs
// before gameplay layers or IK, independently for the animated LOD.
struct CapturedPose {
    LocalPose main, lod;
    std::string lodModel;
};
std::shared_ptr<const CapturedPose> capturePose(Sockets&, Assets&, const Mesh&);
struct PoseTransition {
    std::shared_ptr<const CapturedPose> capture;
    std::string animation, blendAnimation;
    float time = 0, blendTime = 0, blendWeight = 0, weight = 0;
    bool loop = false, blendLoop = false;
};
struct GraphState {
    std::shared_ptr<const Graph> owner;
    std::shared_ptr<MatchPlayback> matching;
    std::shared_ptr<MotionCorrection> correction;
    std::vector<double> bookmarks;
    AnimationGraphFrame3D frame;
    AnimationTick3D tick, outgoing;
    size_t current = 0, previous = 0;
    bool interruptible = true;
    std::shared_ptr<const PoseTransition> transition;
};
} // namespace ifscape::animation
