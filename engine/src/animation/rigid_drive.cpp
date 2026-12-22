#include "rigid_drive.hpp"
#include "spring_read.hpp"
#include <numbers>

namespace ifscape::animation {
using articulation::Frame;
namespace {
glm::quat turn(Vec3 angle) {
    const auto amount = glm::length(angle);
    return amount > 1.e-9f ? glm::angleAxis(amount, angle / amount) : glm::quat(1, 0, 0, 0);
}
Vec3 move(const Frame& f, Vec3 p) {
    return f.rotation * p + f.center;
}
} // namespace

void RigidRig::readDrives(const Rig& rig, const SpringProfile& profile, const Json& data) {
    using namespace spring_read;
    if (!data.is_array() || data.empty() || data.size() > 16)
        throw std::invalid_argument("rigidRig expected 1..16 tracked joints");
    std::vector<const Json*> local(driver.size());
    for (const auto& item : data) {
        fields(item, {"node", "inertia", "mass", "center", "frequency", "damping", "hinge", "swing"});
        const auto i = rig.resolve(item.at("node").get_ref<const std::string&>(), profile.model);
        if (local[i] || (item.contains("hinge") && item.contains("swing")))
            throw std::invalid_argument("rigidRig duplicate drive or drive axis");
        local[i] = &item;
    }
    std::vector<bool> blocked(driver.size());
    for (const auto& a : rig.appends)
        blocked[a.node] = true;
    driveOf.assign(driver.size(), -1);
    for (auto i : rig.hierarchy.order) {
        const int p = rig.nodes[i].parent;
        blocked[i] = blocked[i] || driver[i] != -1 || (p >= 0 && blocked[p]);
        driveOf[i] = p < 0 ? -1 : driveOf[p];
        if (!local[i])
            continue;
        if (blocked[i])
            throw std::invalid_argument("rigidRig drives require an animated chain without physics or append writers");
        const auto& item = *local[i];
        const auto inertia = number(item, "inertia", 0, 1.e-6f, 1.e10f);
        if (!inertia)
            throw std::invalid_argument("rigidRig drive needs rotational inertia");
        auto& d = drives.emplace_back();
        d.node = i;
        d.parent = driveOf[i];
        d.inertia = inertia;
        d.mass = number(item, "mass", 0, 0, 1.e7f);
        if (item.contains("center")) {
            if (d.mass <= 0)
                throw std::invalid_argument("rigidRig drive center requires link mass");
            d.center = point(item.at("center"));
        }
        d.omega = 2 * std::numbers::pi_v<float> * number(item, "frequency", 3, .01f, 120);
        d.damping = number(item, "damping", 1, .01f, 10);
        d.hinge = item.contains("hinge");
        if (d.hinge || item.contains("swing")) {
            const auto axis = point(item.at(d.hinge ? "hinge" : "swing"));
            if (glm::dot(axis, axis) < 1.e-12f)
                throw std::invalid_argument("rigidRig drive axis is zero");
            d.axis = glm::normalize(axis);
        }
        driveOf[i] = int(drives.size()) - 1;
    }
}

void RigidRig::bindContacts(const SpringProfile& profile) {
    if (drives.empty() && (!pressureHz || profile.samples.supports.empty()))
        return;
    if (driveOf.empty())
        driveOf.assign(driver.size(), -1);
    uint64_t active = 0;
    for (const auto& c : profile.samples.contacts)
        active |= c.mask;
    std::vector<bool> used(drives.size());
    for (size_t i = 0; i < profile.capsules.size(); ++i) {
        const auto& capsule = profile.capsules[i];
        // A segment ending exactly at a child pivot (forearm to wrist)
        // belongs to the common chain, not to that child's hand.
        int a = driveOf[capsule.first], b = driveOf[capsule.last];
        while (a != b) {
            auto& deeper = a > b ? a : b;
            deeper = drives[deeper].parent;
        }
        driveForCapsule.push_back(a);
        if (pressureHz && capsule.inside && (active & (uint64_t(1) << i)))
            for (int k = a; k >= 0; k = drives[k].parent)
                used[k] = true;
    }
    if (pressureHz) {
        const auto responds = [&](SpringProfile::Support::Point p) {
            bool free = false;
            for (auto i = p.first; i < p.first + p.count; ++i) {
                const auto& w = profile.samples.influences[i];
                if (!w.weight)
                    continue;
                const auto d = driver[w.link.value_or(w.node)];
                if ((d >= 0 && bindings[d].mode == 1) || pressureGrant[w.node] >= 0)
                    free = true;
                else
                    for (int k = driveOf[w.node]; k >= 0; k = drives[k].parent) {
                        used[k] = true;
                        free = true;
                    }
            }
            return free;
        };
        for (const auto& patch : profile.samples.supports) {
            bool moving = false;
            for (const auto& v : patch.vertices)
                moving |= responds(v);
            if (patch.sweepOuter)
                for (const auto& v : patch.outerFit)
                    responds(v);
            for (const auto& v : patch.samples)
                if (!responds(v) && !moving)
                    throw std::invalid_argument("skin pressure needs a body or joint that can respond");
        }
    }
    for (const auto& b : bindings)
        if (!b.mode && b.node >= 0)
            for (int k = driveOf[b.node]; k >= 0; k = drives[k].parent)
                used[k] = true;
    if (std::find(used.begin(), used.end(), false) != used.end())
        throw std::invalid_argument("rigidRig drive needs a kinematic collider or pressure contact");
}

void rotateDrives(const RigidRig& rig, const RigidPose& state, Pose& pose, const Hierarchy& tree) {
    for (size_t k = 0; k < rig.drives.size(); ++k) {
        const auto angle = state.tracking[k].angle;
        if (glm::dot(angle, angle) == 0)
            continue;
        const auto i = rig.drives[k].node;
        const auto q = glm::normalize(glm::quat_cast(pose.matrices[i]));
        const auto pivot = Vec3(pose.matrices[i][3]);
        auto transform = glm::mat4_cast(glm::normalize(q * turn(angle) * glm::conjugate(q)));
        transform[3] = Vec4(pivot - glm::mat3(transform) * pivot, 1);
        for (auto child : tree.branch(i))
            pose.matrices[child] = transform * pose.matrices[child];
    }
}
void applyDrives(const Mesh& mesh, Pose& pose, const Hierarchy& tree) {
    const auto& state = *mesh.springs;
    if (state.rigid && !state.rigid->tracking.empty() && state.profile->model == mesh.model)
        rotateDrives(*state.profile->rigid, *state.rigid, pose, tree);
}

SkinDrives::SkinDrives(const Pose& source, const SpringProfile& spec, RigidPose& out, const RigidPose* previous,
                       glm::quat rotation)
    : profile(spec), rig(*spec.rigid), state(out), prior(previous), joints(rig.drives.size()),
      levers(joints.size() * rig.bindings.size()), motors(joints.size()), inverse(joints.size() * joints.size()),
      kicks(levers.size()) {
    state.tracking.resize(joints.size());
    for (size_t k = 0; k < joints.size(); ++k) {
        auto& value = state.tracking[k];
        if (prior)
            value = prior->tracking[k];
        const auto& m = source.matrices[rig.drives[k].node];
        value.target = {rotation * Vec3(m[3]) / rig.unit, rotation * glm::normalize(glm::quat_cast(m))};
    }
}

// The transported rest frame includes all upstream turns, never the
// current joint's own correction. Its error is stored in local coordinates.
void SkinDrives::transform(float t, bool start, bool predict) {
    for (size_t k = 0; k < joints.size(); ++k) {
        auto& j = joints[k];
        const auto& value = state.tracking[k];
        const auto& to = value.target;
        const auto& from = prior ? prior->tracking[k].target : to;
        const int p = rig.drives[k].parent;
        const Frame parent = p < 0 ? Frame{} : (start ? joints[p].start : joints[p].stop);
        const Vec3 pivot = move(parent, glm::mix(from.center, to.center, t));
        const auto basis = glm::normalize(parent.rotation * glm::slerp(from.rotation, to.rotation, t));
        if (start) {
            j.pivot = pivot;
            j.basis = basis;
        }
        const auto theta = predict ? value.angle + step * j.freeVelocity : value.angle;
        const auto q = glm::normalize(basis * turn(theta) * glm::conjugate(basis));
        auto& out = start ? j.start : j.stop;
        out = {pivot + q * (parent.center - pivot), glm::normalize(q * parent.rotation)};
    }
}
void SkinDrives::sample(std::vector<springs::Capsule>& volumes, float t, float fraction, float h) {
    std::fill(levers.begin(), levers.end(), Vec3(0));
    step = h;
    endTime = t + fraction;
    transform(t, true, false);
    for (size_t k = 0; k < joints.size(); ++k) {
        const auto& j = joints[k];
        auto& s = state.tracking[k];
        motors[k] = {&rig.drives[k], {j.pivot, j.basis}, s.angle, s.velocity, s.impulse};
        s.impulse = Vec3(0);
    }
    articulation::solveDriveMass(motors, h, inverse);
    for (size_t k = 0; k < joints.size(); ++k) {
        joints[k].freeVelocity = motors[k].prediction;
        joints[k].delta = Vec3(0);
    }
    transform(endTime, false, true);
    for (size_t i = 0; i < volumes.size(); ++i) {
        auto& c = volumes[i];
        const auto& capsule = profile.capsules[i];
        const int first = rig.driveOf[capsule.first], last = rig.driveOf[capsule.last];
        if (capsule.inside) {
            const int k = rig.driveOf[*capsule.inside];
            if (k >= 0)
                c.inside = move(joints[k].start, c.inside);
        }
        if (first < 0 && last < 0)
            continue;
        auto a = c.a, b = a + c.ab;
        auto endA = a + c.da, endB = b + c.da + c.dab;
        if (first >= 0) {
            a = move(joints[first].start, a);
            endA = move(joints[first].stop, endA);
        }
        if (last >= 0) {
            b = move(joints[last].start, b);
            endB = move(joints[last].stop, endB);
        }
        c.a = a;
        c.ab = b - a;
        c.da = endA - a;
        c.dab = endB - b - c.da;
        c.inv = 1 / std::max(glm::dot(c.ab, c.ab), 1.e-12f);
        c.lo = glm::min(a, b) - c.reach(0);
        c.hi = glm::max(a, b) + c.reach(0);
    }
}
void SkinDrives::add(size_t body, size_t capsule, Vec3 point, float weight) {
    addMotor(body, rig.driveForCapsule[capsule], point, weight);
}
void SkinDrives::movePoint(int motor, Vec3& point, Vec3& travel) const {
    const auto& j = joints[motor];
    const auto end = move(j.stop, point + travel);
    point = move(j.start, point);
    travel = end - point;
}
void SkinDrives::addMotor(size_t slot, int motor, Vec3 point, float weight) {
    const auto needed = (slot + 1) * joints.size();
    if (levers.size() < needed) {
        levers.resize(needed, Vec3(0));
        kicks.resize(needed);
    }
    for (int k = motor; k >= 0; k = rig.drives[k].parent)
        levers[slot * joints.size() + k] += (point - joints[k].pivot) * weight;
}
void SkinDrives::normalize(size_t body, float total) {
    const auto n = joints.size(), base = body * n;
    // Cache A^-1 J^T per pressure patch. All normal and friction
    // iterations on the same patch share the same contact Jacobian.
    for (size_t i = 0; i < n; ++i)
        kicks[base + i] = glm::mat3(0);
    for (size_t k = 0; k < n; ++k) {
        auto& r = levers[base + k];
        r /= total;
        if (r == Vec3(0))
            continue;
        glm::mat3 jacobian;
        for (int a = 0; a < 3; ++a)
            jacobian[a] = glm::cross(joints[k].basis * glm::mat3(1)[a], r);
        for (size_t i = 0; i < n; ++i)
            kicks[base + i] += inverse[i * n + k] * glm::transpose(jacobian);
    }
}

float SkinDrives::inverseMass(size_t body, Vec3 axis) const {
    Vec3 response(0);
    for (size_t k = 0; k < joints.size(); ++k) {
        const auto index = body * joints.size() + k;
        response += glm::cross(joints[k].basis * (kicks[index] * axis), levers[index]);
    }
    return std::max(0.f, glm::dot(axis, response));
}
Vec3 SkinDrives::velocityChange(size_t body) const {
    Vec3 velocity(0);
    for (size_t k = 0; k < joints.size(); ++k) {
        const auto& j = joints[k];
        velocity += glm::cross(j.basis * j.delta, levers[body * joints.size() + k]);
    }
    return velocity;
}
bool SkinDrives::apply(size_t body, Vec3 impulse) {
    bool loaded = false;
    for (size_t k = 0; k < joints.size(); ++k) {
        const auto change = kicks[body * joints.size() + k] * impulse;
        joints[k].delta += change;
        loaded |= glm::dot(change, change) > 0;
    }
    return loaded;
}
bool SkinDrives::tracks(size_t body) const {
    const auto& b = rig.bindings[body];
    return !b.mode && b.node >= 0 && rig.driveOf[b.node] >= 0;
}
// The Jolt velocity solve has already ended. Return its net wrench to
// the articulated boundary as momentum for the *next* substep. Never
// multiply an impulse by h, or run the actuator twice in one interval.
void SkinDrives::solved(size_t body, Vec3 center, Vec3 impulse, Vec3 angular) {
    for (int k = rig.driveOf[rig.bindings[body].node]; k >= 0; k = rig.drives[k].parent) {
        const auto& j = joints[k];
        const auto moment = angular + glm::cross(center - j.pivot, impulse);
        state.tracking[k].impulse += glm::conjugate(j.basis) * moment;
    }
}

void SkinDrives::finish(SpringReport3D& report) {
    for (size_t k = 0; k < joints.size(); ++k) {
        const auto& j = joints[k];
        auto& s = state.tracking[k];
        s.velocity = j.freeVelocity + j.delta;
        s.angle += step * s.velocity;
        const auto v = s.velocity / rig.drives[k].omega;
        if (glm::dot(s.angle, s.angle) + glm::dot(v, v) < 1.e-14f)
            s.angle = s.velocity = Vec3(0);
        report.maxDeflection = std::max(report.maxDeflection, glm::degrees(glm::length(s.angle)));
    }
    transform(endTime, false, false);
}
Frame SkinDrives::transfer(size_t body, Frame target) const {
    const int node = rig.bindings[body].node;
    const int k = node < 0 ? -1 : rig.driveOf[node];
    if (k < 0)
        return target;
    const auto& f = joints[k].stop;
    return {move(f, target.center), glm::normalize(f.rotation * target.rotation)};
}
} // namespace ifscape::animation
