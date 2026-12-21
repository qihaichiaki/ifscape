#include "inertia3d.hpp"
#include "layer.hpp"
#include <ifscape/animation3d.hpp>
#include <math.h>

// Upstream uses global math names. Keep them private to this translation unit.
namespace {
namespace motion {
#include "../../../third_party/motion-matching/spring.h"
} // namespace motion
#undef PIf
#undef LN2f

motion::quat rotation(const glm::quat& q) { return {q.w, q.x, q.y, q.z}; }
} // namespace

namespace ifscape {
namespace animation {
struct InertiaPose {
    struct Bone {
        size_t node;
        glm::quat input, filtered, offset{1, 0, 0, 0};
        Vec3 velocity{0};
    };
    std::string model;
    size_t root;
    bool modelSpace, active;
    std::vector<Bone> bones;
};

void advanceInertia(const Rig& rig, Mesh& mesh, const Inertia3D& tick) {
    if (!(tick.seconds >= 0 && tick.seconds <= .1f && tick.halfLife >= 0 && tick.halfLife <= 1 &&
          tick.weight >= 0 && tick.weight <= 1) || tick.exclude.size() > 32 ||
        (tick.modelSpaceRotation && tick.root.empty()))
        throw std::invalid_argument("inertia3D expected 0..0.1 seconds, halfLife and weight in 0..1, up to 32 "
                                    "exclusions and a root for modelSpaceRotation");
    if (tick.seconds == 0 && !tick.reset)
        return;
    Hierarchy fallback;
    if (rig.hierarchy.order.size() != rig.nodes.size())
        fallback.build(rig.nodes);
    const auto& tree = fallback.order.empty() ? rig.hierarchy : fallback;
    Pose pose;
    PoseWorkspace work;
    rig.layerPose(mesh, false, pose, work, tree);
    const layers::Mask mask(rig, tree, tick.root, tick.exclude, mesh.model, work.resolved);
    const auto& local = work.base.nodes;
    const glm::quat parent = tick.modelSpaceRotation ? layers::parentRotation(rig, local, mask.root)
                                                    : glm::quat(1, 0, 0, 0);
    auto* old = mesh.inertia.get();
    if (tick.reset || !old || old->model != mesh.model || old->root != mask.root ||
        old->modelSpace != tick.modelSpaceRotation || tick.seconds < 1.e-6f)
        old = nullptr;
    auto next = std::make_shared<InertiaPose>();
    next->model = mesh.model;
    next->root = mask.root;
    next->modelSpace = tick.modelSpaceRotation;
    next->active = old && tick.weight > 0 && tick.halfLife > 0;
    next->bones.reserve(old ? old->bones.size() : std::count(mask.branches.begin(), mask.branches.end(),
                                                            layers::Mask::Inside));
    // Walk in node index order. A changing exclusion may add or remove a
    // whole subtree without interrupting the inertia on surviving branches.
    size_t cursor = 0;
    for (size_t i = 0; i < local.size(); ++i) {
        if (mask.branches[i] != layers::Mask::Inside || rig.nodes[i].baked)
            continue;
        const glm::quat frame = i == mask.root ? parent : glm::quat(1, 0, 0, 0);
        const glm::quat goal = frame * local[i].rotation;
        auto& out = next->bones.emplace_back(InertiaPose::Bone{i, goal, goal});
        if (!old)
            continue;
        while (cursor < old->bones.size() && old->bones[cursor].node < i)
            ++cursor;
        if (cursor >= old->bones.size() || old->bones[cursor].node != i)
            continue;
        const auto& previous = old->bones[cursor];
        if (!next->active) {
            // Ending a blend must not turn its residual offset into a
            // spike of angular velocity at the next interruption.
            const auto v = motion::quat_differentiate_angular_velocity(rotation(goal), rotation(previous.input),
                                                                      tick.seconds);
            out.velocity = {v.x, v.y, v.z};
            continue;
        }
        auto x = rotation(previous.filtered);
        motion::vec3 v(previous.velocity.x, previous.velocity.y, previous.velocity.z);
        motion::simple_spring_damper_exact(x, v, rotation(goal), tick.halfLife, tick.seconds);
        out.velocity = {v.x, v.y, v.z};
        out.filtered = glm::normalize(glm::quat(x.w, x.x, x.y, x.z));
        const auto blended = glm::slerp(goal, out.filtered, tick.weight);
        out.offset = glm::normalize(glm::conjugate(frame) * blended * glm::conjugate(local[i].rotation));
    }
    mesh.inertia = std::move(next);
}

void applyInertia(const Mesh& mesh, LocalPose& pose) {
    if (mesh.inertia->active && mesh.inertia->model == mesh.model)
        for (const auto& bone : mesh.inertia->bones) {
            auto& q = pose.nodes.at(bone.node).rotation;
            q = glm::normalize(bone.offset * q);
        }
}
} // namespace animation

void Inertia3D::step(Context& c, const std::string& id) const {
    auto& mesh = c.world.get(id).mesh;
    if (!mesh || !mesh->instances.empty())
        throw std::invalid_argument(id + ": inertia3D requires a glTF actor without instances");
    animation::advanceInertia(AnimationPlayer3D::source(c, mesh->model), *mesh, *this);
}
} // namespace ifscape
