#include "presentation.hpp"
#include "camera_history.hpp"
#include <glm/gtc/matrix_inverse.hpp>
#include <ifscape/motion3d.hpp>

namespace ifscape::render {
namespace {
Camera3D blendCamera(const Camera3D& a, const Camera3D& b, float t) {
    if (t >= 1)
        return b;
    if (t <= 0)
        return a;
    Camera3D out = b;
    out.eye = glm::mix(a.eye, b.eye, t);
    out.target = glm::mix(a.target, b.target, t);
    out.up = glm::normalize(glm::mix(a.up, b.up, t));
    if (glm::length(glm::cross(out.target - out.eye, out.up)) < 1e-5f)
        return b;
    out.fov = glm::mix(a.fov, b.fov, t);
    out.height = glm::mix(a.height, b.height, t);
    if (a.focus > 0 || b.focus > 0)
        out.focus = glm::mix(a.focusDistance(), b.focusDistance(), t);
    out.aperture = glm::mix(a.aperture, b.aperture, t);
    out.focusRadius = glm::mix(a.focusRadius, b.focusRadius, t);
    if (a.cutaway && b.cutaway) {
        auto& k = *out.cutaway;
        k.center = glm::mix(a.cutaway->center, b.cutaway->center, t);
        k.height = glm::mix(a.cutaway->height, b.cutaway->height, t);
        k.radius = glm::mix(a.cutaway->radius, b.cutaway->radius, t);
        k.feather = glm::mix(a.cutaway->feather, b.cutaway->feather, t);
    }
    return out;
}
// A mouse sample can arrive between fixed steps. Keep the actor and pivot
// on the presentation clock, but use the latest *measured* bearing. When
// the next tick consumes that sample, never blend back to the old bearing.
glm::mat3 orbitFrame(const Camera3D& camera) {
    const auto back = glm::normalize(camera.eye - camera.target);
    const auto right = glm::normalize(glm::cross(camera.up, back));
    return {right, glm::cross(back, right), back};
}
void pointerView(const Context& c, const Camera3D& a, uint64_t start, float t, Camera3D& out) {
    const auto& b = c.world.camera3d;
    if (!b.pointer || b.ortho || !c.input.held("POINTER_LOCK") || c.input.pressed("POINTER_LOCK") ||
        c.input.cancelled() || a.up != Vec3(0, 1, 0) || b.up != a.up)
        return;
    const auto& o = *b.pointer;
    const Vec2 delta = c.input.delta * o.sensitivity;
    const bool consumed = o.lastMotion > start && t < 1;
    if ((!consumed && delta == Vec2(0)) || !std::isfinite(delta.x) || !std::isfinite(delta.y))
        return;
    // The optical axis need not go through the pivot. Interpolate the
    // shoulder offset and the arm length in their respective local frames.
    if (!a.pointer && t < 1)
        return;
    const auto pivot = t < 1 ? glm::mix(a.pointer->pivot, o.pivot, t) : o.pivot;
    Vec3 local = glm::transpose(orbitFrame(b)) * (b.eye - o.pivot);
    if (t < 1)
        local = glm::mix(glm::transpose(orbitFrame(a)) * (a.eye - a.pointer->pivot), local, t);
    const auto back = orbitFrame(consumed ? b : out)[2];
    const auto yaw = std::atan2(back.x, back.z) + glm::radians(delta.x);
    const auto pitch = glm::radians(
        glm::clamp(glm::degrees(std::asin(glm::clamp(back.y, -1.f, 1.f))) + delta.y, o.pitch.x, o.pitch.y));
    const Vec3 right(std::cos(yaw), 0, -std::sin(yaw));
    const Vec3 axis(-right.z * std::cos(pitch), std::sin(pitch), right.x * std::cos(pitch));
    const Vec3 eye = pivot + glm::mat3(right, glm::cross(axis, right), axis) * local;
    // Defer a blocked preview to the game's obstruction / shoulder solver.
    CameraBoom probe;
    probe.radius = o.radius;
    probe.mask = o.mask;
    if (glm::distance(probe.resolve(c, pivot, eye, o.ignore), eye) > .0001f)
        return;
    const auto reach = glm::mix(glm::distance(a.eye, a.target), glm::distance(b.eye, b.target), t);
    out.eye = eye;
    out.target = eye - reach * axis;
}
// Keep reflections on a consistent axis. A singular scale or shear does
// not describe a rotating joint. In that case keep the authored endpoint.
bool decompose(const Mat4& m, Vec3& scale, glm::quat& rotation) {
    glm::mat3 axes(m);
    for (int i = 0; i < 3; ++i) {
        scale[i] = glm::length(axes[i]);
        if (scale[i] < 1e-6f)
            return false;
        axes[i] /= scale[i];
    }
    const auto det = glm::determinant(axes);
    if (std::abs(det) < .99999f)
        return false;
    if (det < 0) {
        axes[0] *= -1.f;
        scale.x *= -1.f;
    }
    rotation = glm::normalize(glm::quat_cast(axes));
    return true;
}
Mat4 blendTransform(const Mat4& a, const Mat4& b, float t) {
    if (t >= 1 || a == b)
        return b;
    if (t <= 0)
        return a;
    Mat4 out = b;
    if (glm::mat3(a) != glm::mat3(b)) {
        Vec3 sa, sb;
        glm::quat ra, rb;
        if (!decompose(a, sa, ra) || !decompose(b, sb, rb) || sa.x * sb.x < 0)
            return b;
        const auto scale = glm::mix(sa, sb, t);
        out = glm::mat4_cast(glm::normalize(glm::slerp(ra, rb, t)));
        for (int i = 0; i < 3; ++i)
            out[i] *= scale[i];
    }
    out[3] = glm::mix(a[3], b[3], t);
    return out;
}
} // namespace
void Presentation::reset() {
    context_ = nullptr;
    bodies_.clear();
    actors_.clear();
    catchupWorkspace_ = {};
    catchupPose_ = {};
    delay = 0;
    weight_ = 1;
}
void Presentation::retainPrevious(const Context& c, const LoadedRig& loaded) {
    // One more tick is still due. A longer gap must reset at the next draw.
    if (context_ != &c || c.frame <= now_.tick || c.frame - now_.tick >= 3)
        return;
    if (c.frozen || c.worldTime < now_.time || cameraHistory::cut(now_.camera, c.world.camera3d)) {
        reset();
        return;
    }
    // Replace only the source endpoint. Leave the last displayed camera,
    // temporal history and GPU state untouched until the actual draw.
    const auto last = now_.tick;
    now_ = {c.world.camera3d, c.worldTime, c.frame};
    for (const auto& [id, e] : c.world.entities()) {
        if (!e.visible)
            continue;
        const auto found = bodies_.find(e.instance);
        if (found == bodies_.end() || found->second.tick != last)
            continue;
        auto& body = found->second;
        const auto matrix = e.parent.empty() ? e.matrix() : c.world.matrix(id);
        if (glm::distance(Vec3(body.current[3]), Vec3(matrix[3])) > 1.5f)
            continue;
        body.current = matrix;
        body.tick = c.frame;
        if (!e.mesh || e.mesh->deformation || e.mesh->color.a <= 0)
            continue;
        // Re-evaluate only the already tracked levels of an unchanged rig.
        // This reads the solved spring state and never advances the solver.
        for (auto it = actors_.lower_bound({e.instance, false});
             it != actors_.end() && it->first.first == e.instance; ++it) {
            auto& actor = it->second;
            const bool lod = it->first.second;
            if (!actor.rig || actor.tick != last || loaded(lod ? e.mesh->lodModel : e.mesh->model) != actor.rig)
                continue;
            actor.rig->evaluate(*e.mesh, lod, catchupPose_, catchupWorkspace_, animation::PoseOutput::Skin);
            actor.store(catchupPose_);
            actor.tick = c.frame;
        }
    }
}
void Presentation::begin(const Context& c, float fraction) {
    camera = c.world.camera3d;
    time = c.worldTime;
    if (fraction < 0 || c.frozen) {
        if (active())
            reset();
        return;
    }
    remaining_ = 16384; // bound saved joints and morph weights in large crowds
    const Sample input{camera, time, c.frame};
    if (context_ != &c || c.frame < now_.tick || c.frame - now_.tick > 3 || time < now_.time ||
        cameraHistory::cut(now_.camera, camera)) {
        reset();
        context_ = &c;
        before_ = now_ = input;
    } else if (c.frame != now_.tick) {
        std::erase_if(bodies_, [&](const auto& row) { return row.second.tick != now_.tick; });
        std::erase_if(actors_, [&](const auto& row) { return row.second.tick != now_.tick; });
        before_ = now_;
        now_ = input;
    }
    // Real-time catch-up retains the penultimate solution. Callers that
    // provide sparse samples still stay at most one tick behind.
    const auto span = float(now_.tick - before_.tick);
    delay = span > 0 ? 1.f - std::min(fraction, 1.f) : 0.f;
    weight_ = span > 0 ? 1.f - delay / span : 1.f;
    camera = blendCamera(before_.camera, camera, weight_);
    pointerView(c, before_.camera, before_.tick, weight_, camera);
    time = std::lerp(before_.time, time, double(weight_));
}
Mat4 Presentation::object(uint64_t id, const Mat4& current) {
    if (!active() || !id || (bodies_.size() >= 32768 && !bodies_.contains(id)))
        return current;
    auto [it, fresh] = bodies_.try_emplace(id);
    auto& body = it->second;
    if (fresh || body.tick != now_.tick) {
        body.pair =
            !fresh && body.tick == before_.tick && glm::distance(Vec3(body.current[3]), Vec3(current[3])) <= 1.5f;
        body.previous = body.current;
        body.current = current;
        body.tick = now_.tick;
    }
    return body.pair ? blendTransform(body.previous, current, weight_) : current;
}
void Presentation::Actor::store(const animation::Pose& current) {
    toWeights = current.morphs;
    to.resize(current.matrices.size());
    // Recover local transforms AFTER IK and secondary motion. Blending
    // absolute joint positions would shorten chains during a fast turn.
    for (size_t i = 0; i < rig->nodes.size(); ++i) {
        const int parent = rig->nodes[i].parent;
        if (parent < 0)
            to[i] = current.matrices[i];
        else {
            const auto& basis = current.matrices[parent];
            if (std::abs(glm::determinant(glm::mat3(basis))) < 1e-10f) {
                rig = nullptr;
                return;
            }
            to[i] = glm::affineInverse(basis) * current.matrices[i];
        }
    }
}
const animation::Pose& Presentation::pose(uint64_t id, bool distant, const animation::Rig& rig,
                                          const animation::Pose& current) {
    const size_t cost = current.matrices.size() + current.morphs.size();
    if (!active() || !id || !cost || cost > remaining_ || !bodies_.contains(id))
        return current;
    remaining_ -= cost;
    auto& actor = actors_[{id, distant}];
    if (actor.rig != &rig || actor.tick != now_.tick) {
        actor.pair = actor.rig == &rig && actor.tick == before_.tick && bodies_.at(id).pair;
        actor.rig = &rig;
        actor.tick = now_.tick;
        actor.from.swap(actor.to);
        actor.fromWeights.swap(actor.toWeights);
        actor.store(current);
        if (!actor.rig)
            return current;
    }
    if (!actor.pair || weight_ >= 1)
        return current;
    auto& out = actor.result;
    out.matrices.resize(actor.to.size());
    for (const size_t i : rig.hierarchy.order) {
        const int parent = rig.nodes[i].parent;
        const auto local = blendTransform(actor.from[i], actor.to[i], weight_);
        out.matrices[i] = parent < 0 ? local : out.matrices[parent] * local;
    }
    out.morphs.resize(actor.toWeights.size());
    for (size_t i = 0; i < out.morphs.size(); ++i)
        out.morphs[i] = glm::mix(actor.fromWeights[i], actor.toWeights[i], weight_);
    rig.skin(out);
    return out;
}
} // namespace ifscape::render
