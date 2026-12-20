#pragma once
#include <ifscape/animation_graph3d.hpp>
#include "rig.hpp"

namespace ifscape::animation {
struct MatchPlayback;
// Capture base joints and morphs before gameplay layers and IK. The optional
// velocity data contains finite displacements at the end of the decay.
struct PoseDrift {
    struct Delta {
        Vec3 translation;
        glm::quat rotation;
    };
    std::vector<Delta> bones;
    std::vector<float> morphs;
    void measure(const LocalPose& before, const LocalPose& start, double seconds);
    void apply(LocalPose& source, float progress) const;
    static float progress(double seconds);
};
struct CapturedPose {
    LocalPose main, lod;
    PoseDrift drift, lodDrift;
    std::string lodModel;
    std::optional<std::array<Vec3, 2>> feet;
    std::shared_ptr<const MotionCorrection> contact;
};
std::shared_ptr<CapturedPose> capturePose(Sockets&, Assets&, const Mesh&, const Mesh* prior = nullptr,
                                          double interval = 0);
struct PoseTransition {
    std::shared_ptr<const CapturedPose> capture;
    std::string animation, blendAnimation;
    float time = 0, blendTime = 0, blendWeight = 0, weight = 0;
    float drift = 0, sourceContact = 0;
    bool loop = false, blendLoop = false;
};
// One player cursor, never a chain of graph states. Only graphs requesting
// inertial blends need history, and no skeleton is sampled to record it.
struct GraphHistory {
    size_t state{};
    AnimationTick3D tick;
    std::string lodModel;
    std::shared_ptr<const PoseTransition> transition;
};
struct GraphState {
#ifndef IFSCAPE_RELEASE
    uint64_t evaluatedAt = 0; // a held pose can outlive the events from its last step
#endif
    std::shared_ptr<const Graph> owner;
    std::shared_ptr<MatchPlayback> matching;
    std::shared_ptr<MotionCorrection> correction;
    std::shared_ptr<GraphHistory> history;
    std::vector<double> bookmarks;
    AnimationGraphFrame3D frame;
    AnimationTick3D tick, outgoing;
    size_t current = 0, previous = 0;
    bool interruptible = true;
    std::shared_ptr<const PoseTransition> transition;
};
} // namespace ifscape::animation
