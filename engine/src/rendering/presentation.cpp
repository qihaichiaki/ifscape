#include "presentation.hpp"
#include "camera_history.hpp"
#include <glm/gtc/matrix_inverse.hpp>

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
    return out;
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
    delay = 0;
    weight_ = 1;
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
    // A delayed display may miss one or two fixed steps. Do not slow it
    // by an entire display frame: always sample at most one tick behind.
    const auto span = float(now_.tick - before_.tick);
    delay = span > 0 ? 1.f - std::min(fraction, 1.f) : 0.f;
    weight_ = span > 0 ? 1.f - delay / span : 1.f;
    camera = blendCamera(before_.camera, camera, weight_);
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
        actor.toWeights = current.morphs;
        actor.to.resize(current.matrices.size());
        // Recover local transforms AFTER IK and secondary motion. Blending
        // absolute joint positions would shorten chains during a fast turn.
        for (size_t i = 0; i < rig.nodes.size(); ++i) {
            const int parent = rig.nodes[i].parent;
            if (parent < 0)
                actor.to[i] = current.matrices[i];
            else {
                const auto& basis = current.matrices[parent];
                if (std::abs(glm::determinant(glm::mat3(basis))) < 1e-10f) {
                    actor.rig = nullptr;
                    return current;
                }
                actor.to[i] = glm::affineInverse(basis) * current.matrices[i];
            }
        }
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
