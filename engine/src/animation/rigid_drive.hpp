#pragma once
#include "rigid_rig.hpp"
#include "spring_contact.hpp"

namespace ifscape::animation {
// Small, local rotations about the authored pose. Only contacts on a
// descendant consume effective mass. The Jolt cloth keeps its full graph.
class SkinDrives final : public articulation::Boundary {
    using Frame = articulation::Frame;
    struct Joint {
        Frame start, stop;
        glm::quat basis{1, 0, 0, 0};
        Vec3 pivot{0}, freeVelocity{0}, delta{0};
    };
    const SpringProfile& profile;
    const RigidRig& rig;
    RigidPose& state;
    const RigidPose* prior;
    std::vector<Joint> joints;
    // The lever for one pressure is the weighted sum over contact points
    // that act on this joint. Only the hand's share can load its wrist.
    std::vector<Vec3> levers;
    std::vector<articulation::MotorSample> motors;
    std::vector<glm::mat3> inverse, kicks;
    float step{}, endTime{};
    void transform(float t, bool start, bool predict);

  public:
    SkinDrives(const Pose& source, const SpringProfile& profile, RigidPose& state, const RigidPose* prior,
               glm::quat rotation);
    void sample(std::vector<springs::Capsule>& volumes, float t, float fraction, float h);
    void add(size_t body, size_t capsule, Vec3 point, float weight);
    void movePoint(int motor, Vec3& point, Vec3& travel) const;
    void addMotor(size_t slot, int motor, Vec3 point, float weight);
    size_t count() const { return joints.size(); }
    void normalize(size_t body, float total);
    float inverseMass(size_t body, Vec3 axis) const override;
    Vec3 velocityChange(size_t body) const override;
    bool apply(size_t body, Vec3 impulse) override;
    bool tracks(size_t body) const override;
    void solved(size_t body, Vec3 center, Vec3 impulse, Vec3 angular) override;
    void finish(SpringReport3D& report) override;
    Frame transfer(size_t body, Frame target) const override;
};
} // namespace ifscape::animation
