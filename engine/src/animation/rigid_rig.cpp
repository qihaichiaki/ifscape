#include "rigid_rig.hpp"
#include "spring_read.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::animation {
namespace {
using namespace spring_read;
using articulation::Frame;
unsigned index(const Json& item, const char* key, size_t size) {
    const auto& value = item.at(key);
    if (!value.is_number_integer() || value.get<uint64_t>() >= size)
        throw std::invalid_argument(std::string("rigidRig invalid index: ") + key);
    return value.get<unsigned>();
}
Frame frame(const Json& data) {
    const auto a = point(data.at("yxz"));
    return {point(data.at("center")), glm::angleAxis(a.y, Vec3(0, 1, 0)) * glm::angleAxis(a.x, Vec3(1, 0, 0)) *
                                          glm::angleAxis(a.z, Vec3(0, 0, 1))};
}
glm::quat orientation(const Mat4& m) {
    const auto q = glm::normalize(glm::quat_cast(m));
    auto basis = glm::mat3_cast(q);
    for (int i = 0; i < 3; ++i) {
        auto error = basis[i] - Vec3(m[i]);
        if (!(glm::dot(error, error) < 1.e-5f))
            throw std::invalid_argument("rigidRig needs rigid bone transforms");
    }
    return q;
}
Mat4 correction(glm::quat rotation, Vec3 pivot, Vec3 moved) {
    auto transform = glm::mat4_cast(rotation);
    transform[3] = Vec4(moved - rotation * pivot, 1);
    return transform;
}
} // namespace

RigidRig::RigidRig(const Rig& rig, const std::string& path, const Json& data) {
    using namespace spring_read;
    fields(data, {"schema", "unit", "teleport", "substeps", "iterations", "warmup", "gravity", "inertia", "bodies",
                  "joints", "grants"});
    unit = number(data, "unit", 1, .0001f, 100);
    articulation::Settings settings;
    settings.gravity = point(data.at("gravity"));
    settings.inertia = axes(data, "inertia", Vec3(1), 0, 2);
    settings.substeps = spring_read::count(data, "substeps", 2);
    settings.iterations = data.contains("iterations") ? index(data, "iterations", 65) : 10;
    settings.warmup = data.contains("warmup") ? index(data, "warmup", 241) : 0;
    const auto& bodies = data.at("bodies");
    const auto& joints = data.at("joints");
    if (!settings.iterations || !bodies.is_array() || bodies.empty() || bodies.size() > 4096 || !joints.is_array() ||
        joints.size() > 8192)
        throw std::invalid_argument("rigidRig expected 1..4096 bodies, up to 8192 joints and 1..64 iterations");
    driver.assign(rig.nodes.size(), -1);
    const auto node = [&](const Json& key) { return rig.resolve(key.get_ref<const std::string&>(), path); };
    for (const auto& item : bodies) {
        fields(item, {"node", "mode", "shape", "group", "mask", "mass", "drag", "spin", "friction", "restitution",
                      "size", "center", "yxz", "wind"});
        auto& b = settings.bodies.emplace_back();
        b.bind = frame(item);
        b.mode = index(item, "mode", 3);
        b.shape = index(item, "shape", 3);
        b.group = index(item, "group", 16);
        b.mask = index(item, "mask", 65536);
        b.mass = number(item, "mass", 1, b.mode ? .0001f : 0, 1.e6f);
        b.drag = number(item, "drag", 0, 0, 1.e6f);
        b.spin = number(item, "spin", 0, 0, 1.e6f);
        b.friction = number(item, "friction", 0, 0, 100);
        b.restitution = number(item, "restitution", 0, 0, 1);
        b.wind = number(item, "wind", 0, 0, 100);
        b.size = point(item.at("size"));
        if (b.size.x < .0001f || (b.shape == 1 && (b.size.y < .0001f || b.size.z < .0001f)) ||
            (b.shape == 2 && b.size.y < 0))
            throw std::invalid_argument("rigidRig invalid shape dimensions");
        int i = item.at("node").is_null() ? -1 : int(node(item.at("node")));
        auto offset = b.bind;
        if (i >= 0) {
            const auto& bind = rig.bindPose.matrices.at(i);
            auto inverse = glm::conjugate(orientation(bind));
            offset = {inverse * (b.bind.center - Vec3(bind[3]) / unit), inverse * b.bind.rotation};
            // Several masses can drive one bone. Keep all in the constraint
            // graph, but publish only the last dynamic writer in file order.
            if (b.mode)
                driver[i] = int(bindings.size());
        }
        bindings.push_back({i, b.mode, offset});
    }
    for (const auto& item : joints) {
        fields(item, {"a", "b", "center", "yxz", "minTravel", "maxTravel", "minAngle", "maxAngle", "spring", "torque",
                      "iterations"});
        auto& j = settings.joints.emplace_back();
        j.bind = frame(item);
        j.a = index(item, "a", bodies.size());
        j.b = index(item, "b", bodies.size());
        j.iterations = item.contains("iterations") ? index(item, "iterations", 65) : 0;
        if (!bindings[j.a].mode && !bindings[j.b].mode)
            throw std::invalid_argument("rigidRig needs a dynamic joint endpoint");
        j.minTravel = point(item.at("minTravel"));
        j.maxTravel = point(item.at("maxTravel"));
        j.minAngle = point(item.at("minAngle"));
        j.maxAngle = point(item.at("maxAngle"));
        j.spring = axes(item, "spring", Vec3(0), 0, 1.e6f);
        j.torque = axes(item, "torque", Vec3(0), 0, 1.e6f);
    }
    if (auto it = data.find("grants"); it != data.end()) {
        if (!it->is_array() || it->size() > driver.size())
            throw std::invalid_argument("rigidRig expected a list of bone grants");
        for (const auto& item : *it) {
            fields(item, {"node", "source", "shift", "turn"});
            const size_t i = node(item.at("node")), src = node(item.at("source"));
            if (driver[i] != -1 || driver[src] < 0)
                throw std::invalid_argument("rigidRig expected one dynamic writer per grant and a free receiver");
            driver[i] = -2 - int(grants.size());
            grants.push_back({i, src, number(item, "shift", 0, -10, 10), number(item, "turn", 0, -10, 10)});
        }
    }
    // Include unkeyed tips as well as descendants of a grant. The incoming
    // pose may already have IK and non-physics animation layers applied.
    std::vector<bool> affected(driver.size());
    for (auto i : rig.hierarchy.order) {
        auto parent = rig.nodes[i].parent;
        if (driver[i] >= 0)
            ++count;
        if (driver[i] != -1 || (parent >= 0 && affected[parent])) {
            affected[i] = true;
            order.push_back(i);
        }
    }
    solver = articulation::create(std::move(settings));
}

void advanceRigidRig(const Rig& rig, const Pose& source, SpringPose& next, const SpringPose* prior, glm::quat rotation,
                     float scale, const SpringTick3D& tick) {
    const auto& spec = *next.profile->rigid;
    const RigidPose* previous = prior ? prior->rigid.get() : nullptr;
    // A yaw-only matrix can change its column length by a few ulps.
    if (previous && std::abs(previous->scale - scale) > scale * 1.e-5f)
        previous = nullptr;
    auto out = std::make_shared<RigidPose>();
    out->scale = scale;
    auto& state = out->history;
    state.targets.reserve(spec.bindings.size());
    auto& report = next.report;
    report.reset = !previous;
    report.joints = spec.count;
    for (const auto& b : spec.bindings) {
        Mat4 pose = b.node >= 0 ? source.matrices.at(b.node) : Mat4(1);
        // A collider attached below a physics grant sees the last completed
        // correction on top of this frame's animation. No algebraic loop.
        if (!b.mode && previous && b.node >= 0)
            pose = previous->correction.at(b.node) * pose;
        const auto q = rotation * orientation(pose);
        auto center = rotation * (Vec3(pose[3]) / spec.unit) + q * b.offset.center;
        if (!(glm::dot(center, center) < 1.e12f))
            throw std::invalid_argument("rigidRig invalid body target");
        state.targets.push_back({center, q * b.offset.rotation});
    }
    spec.solver->step(state, previous ? &previous->history : nullptr, next.origin, spec.unit * scale, tick, report);
    const auto inverse = glm::conjugate(rotation);
    out->correction.resize(spec.driver.size(), Mat4(1));
    // Compute the physical delta of each driver before walking the hierarchy.
    // An append source may appear after its receiving bone in glTF order.
    for (auto i : spec.order) {
        int d = spec.driver[i];
        if (d < 0)
            continue;
        const auto& b = spec.bindings[d];
        const auto& f = state.solved[d];
        const auto& animated = source.matrices[i];
        const auto q = glm::normalize(inverse * f.rotation * glm::conjugate(b.offset.rotation));
        const auto p = (inverse * f.center - q * b.offset.center) * spec.unit;
        const auto delta = q * glm::conjugate(orientation(animated));
        out->correction[i] = correction(delta, Vec3(animated[3]), p);
        report.maxAngle = std::max(report.maxAngle, glm::degrees(glm::angle(delta.w < 0 ? -delta : delta)));
    }
    for (auto i : spec.order) {
        const auto d = spec.driver[i];
        const auto parent = rig.nodes[i].parent;
        const auto inherited = parent >= 0 ? out->correction[parent] : Mat4(1);
        const auto pivot = source.matrices[i][3];
        auto& change = out->correction[i];
        if (d == -1)
            change = inherited;
        else if (d < 0) {
            const auto& g = spec.grants[-d - 2];
            const auto& driver = out->correction[g.source];
            const auto reference = source.matrices[g.source][3];
            const auto shift = Vec3(driver * reference - reference);
            const auto turn = glm::slerp(glm::quat(1, 0, 0, 0), glm::quat_cast(driver), g.turn);
            change = inherited * correction(turn, Vec3(pivot), Vec3(pivot) + shift * g.shift);
        } else {
            // Mode 2 keeps the animated local translation, including any
            // motion passed down by the physical parent.
            if (spec.bindings[d].mode == 2)
                change[3] += inherited * pivot - change * pivot;
            const auto offset = Vec3(change * pivot - pivot) * scale;
            report.maxOffset = std::max(report.maxOffset, glm::length(offset));
            if (previous && tick.seconds > 1.e-6f) {
                auto v = (Vec3((change - previous->correction[i]) * pivot) * scale) / tick.seconds;
                report.rmsSpeed += glm::dot(v, v);
            }
        }
    }
    report.rmsSpeed = std::sqrt(report.rmsSpeed / float(std::max<size_t>(1, report.joints)));
    next.rigid = std::move(out);
}
} // namespace ifscape::animation
