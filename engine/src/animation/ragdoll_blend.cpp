#include "ragdoll.hpp"
#include <algorithm>
#include <cmath>
#include <numbers>

namespace ifscape::animation {
namespace {
using Q = Quaternion;
constexpr Vec3 xAxis(1, 0, 0), yAxis(0, 1, 0), zAxis(0, 0, 1);
struct Path {
    BodyFrame source, goal, fallen, output;
    Vec3 tip;
    bool solved = false;
};
float yaw(Vec3 v) {
    return std::atan2(v.x, v.z);
}
float turn(float a, float b, float weight) {
    return a + weight * std::remainder(b - a, 2 * std::numbers::pi_v<float>);
}
Q swing(float angle, float height) {
    return glm::angleAxis(angle, yAxis) * glm::angleAxis(-std::asin(std::clamp(height, -1.f, 1.f)), xAxis);
}
Q mix(Q a, Q b, float weight) {
    return glm::normalize(glm::slerp(a, b, weight));
}

// Interpolate azimuth and endpoint height, then restore axial twist. A
// shortest 3D arc between horizontal bones can pass straight through a floor.
Q single(const Path& p, float weight) {
    const auto a = p.goal.rotation * p.tip, b = p.fallen.rotation * p.tip;
    const float length = glm::length(p.tip);
    const auto qa = swing(yaw(a), a.y / length), qb = swing(yaw(b), b.y / length);
    const float h = glm::mix(p.goal.point.y + a.y, p.fallen.point.y + b.y, weight) - p.output.point.y;
    const auto roll = mix(glm::conjugate(qa) * p.goal.rotation, glm::conjugate(qb) * p.fallen.rotation, weight);
    return swing(turn(yaw(a), yaw(b), weight), h / length) * roll;
}

struct Limb {
    float heading, pole, bend, tipY;
    Q upper, lower;
};
std::optional<Limb> measure(const BodyFrame& a, const BodyFrame& b, Vec3 u, Vec3 v, Vec3 axis) {
    u = a.rotation * u;
    v = b.rotation * v;
    const auto sum = u + v;
    const float length = glm::length(sum);
    if (length < 1.e-5f)
        return {};
    const float heading = yaw(sum);
    const auto aim = swing(heading, sum.y / length);
    const auto n = glm::conjugate(aim) * (b.rotation * axis);
    const auto pole = std::atan2(n.y, n.x);
    const auto plane = aim * glm::angleAxis(pole, zAxis);
    const auto angle = [&](Vec3 d) {
        const auto q = glm::conjugate(plane) * d;
        return std::atan2(q.y, q.z);
    };
    const float first = angle(u), second = angle(v);
    return Limb{heading,
                pole,
                first - second,
                a.point.y + sum.y,
                glm::conjugate(plane * glm::angleAxis(-first, xAxis)) * a.rotation,
                glm::conjugate(plane * glm::angleAxis(-second, xAxis)) * b.rotation};
}

// Solve the two segments as one hinged limb. Interpolating them separately
// can reverse the elbow or knee while keeping both endpoints above ground.
bool pair(Path& u, Path& v, Vec3 axis, float weight) {
    const auto a = measure(u.goal, v.goal, u.tip, v.tip, axis);
    const auto b = measure(u.fallen, v.fallen, u.tip, v.tip, axis);
    if (!a || !b)
        return false;
    const float l = glm::length(u.tip), r = glm::length(v.tip);
    const float bend = glm::mix(a->bend, b->bend, weight);
    const float along = l + r * std::cos(bend), across = r * std::sin(bend);
    const float length = std::hypot(along, across);
    if (length < 1.e-5f)
        return false;
    const float first = std::atan2(across, along), second = first - bend;
    const float y = std::clamp((glm::mix(a->tipY, b->tipY, weight) - u.output.point.y) / length, -1.f, 1.f);
    float pole = glm::mix(a->pole, b->pole, weight);
    // Keep a low elbow/knee near its lower endpoint height. Fade this
    // correction near full extension, where the pole becomes ill-defined.
    const float spread = std::sin(first) * std::sqrt(1 - y * y);
    if (spread > .05f) {
        const float low = std::min(v.goal.point.y, v.fallen.point.y) - .005f * l;
        const float line = u.output.point.y + l * std::cos(first) * y;
        const float range = std::acos(std::clamp((low - line) / (spread * l), -1.f, 1.f));
        pole = glm::mix(pole, std::clamp(pole, -range, range), glm::smoothstep(.05f, .35f, spread));
    }
    const auto plane = swing(turn(a->heading, b->heading, weight), y) * glm::angleAxis(pole, zAxis);
    u.output.rotation = plane * glm::angleAxis(-first, xAxis) * mix(a->upper, b->upper, weight);
    v.output.rotation = plane * glm::angleAxis(-second, xAxis) * mix(a->lower, b->lower, weight);
    v.solved = true;
    return true;
}
} // namespace

RagdollFrame3D blendRecovery(const Context& c, const Rig& rig, const std::string& actor,
                             std::span<const BoneBody> links, const std::string& clip, float weight) {
    Mesh goal;
    goal.model = c.world.get(actor).mesh->model;
    goal.animation = clip;
    goal.loop = false;
    Pose pose;
    PoseWorkspace work;
    rig.evaluate(goal, false, pose, work, PoseOutput::Sockets);
    const auto model = c.world.matrix(actor);
    const auto inverse = glm::conjugate(boneFrame(model, actor).rotation);
    std::array<Path, 16> poses;
    for (size_t i = 0; i < links.size(); ++i) {
        const auto& link = links[i];
        auto& p = poses[i];
        const auto node = rig.resolve(link.node, goal.model);
        rig.resolveJoint(pose, work, node);
        p.source = boneFrame(c.socket(actor, link.node), link.node);
        p.goal = boneFrame(model * pose.matrices[node], link.node);
        p.fallen = {link.frozen.point + link.frozen.rotation * link.boneLocal.point,
                    link.frozen.rotation * link.boneLocal.rotation};
        p.tip = glm::conjugate(link.boneLocal.rotation) * (-2.f * link.boneLocal.point);
    }
    RagdollFrame3D out;
    out.pivot = poses[0].fallen.point;
    out.constraints.reserve(links.size());
    for (size_t i = 0; i < links.size(); ++i) {
        const auto& link = links[i];
        auto& p = poses[i];
        Q inherited(1, 0, 0, 0);
        if (link.parent < 0) {
            p.output.point = glm::mix(p.goal.point, out.pivot, weight);
            out.offset = p.output.point - p.source.point;
        } else {
            const auto& parent = poses[link.parent];
            inherited = parent.output.rotation * glm::conjugate(parent.source.rotation);
            p.output.point = parent.output.point + inherited * (p.source.point - parent.source.point);
        }
        if (!p.solved &&
            (link.hingeChild < 0 || !pair(p, poses[link.hingeChild], links[link.hingeChild].hingeAxis, weight)))
            p.output.rotation = single(p, weight);
        auto& rule = out.constraints.emplace_back();
        rule.type = "rotate";
        rule.node = link.node;
        const auto delta = glm::normalize(p.output.rotation * glm::conjugate(inherited * p.source.rotation));
        rule.target = glm::degrees(inverse * rotationVector(delta));
    }
    return out;
}
} // namespace ifscape::animation
