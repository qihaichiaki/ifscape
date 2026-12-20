#include <ifscape/reaction3d.hpp>
#include "runtime/runtime.hpp"
#include <array>
#include <algorithm>
#include <cmath>
#include <numbers>
#include <stdexcept>

namespace ifscape {
namespace {
using Vector = glm::dvec3;
using Batch = std::array<Vector, 16>;

bool finiteVector(Vector v) {
    return std::isfinite(glm::dot(v, v));
}

void validate(std::span<const ReactionLink3D> links, std::span<const ReactionHit3D> hits,
              std::span<const Reaction3D::Joint> history, double seconds) {
    if (links.empty() || links.size() > 16)
        throw std::invalid_argument("reaction3D needs 1..16 links");
    if (!(std::isfinite(seconds) && seconds >= 0))
        throw std::invalid_argument("reaction3D seconds must be finite and non-negative");
    if (hits.size() > 64)
        throw std::invalid_argument("reaction3D accepts up to 64 hits in one tick");
    for (size_t i = 0; i < hits.size(); ++i)
        if (!finiteVector(hits[i].point) || !finiteVector(hits[i].impulse))
            throw std::invalid_argument("reaction3D hits[" + std::to_string(i) +
                                        "] needs a finite world point and impulse");
    if (!history.empty() && history.size() != links.size())
        throw std::invalid_argument("reaction3D chain size changed, reset its state");
    for (size_t i = 0; i < links.size(); ++i) {
        const auto& link = links[i];
        if (link.node.empty())
            throw std::invalid_argument("reaction3D link needs a joint name");
        for (size_t j = 0; j < i; ++j)
            if (link.node == links[j].node)
                throw std::invalid_argument("duplicate reaction3D joint " + link.node);
        if (!(link.inertia > 0 && std::isfinite(link.inertia) && link.frequency > 0 && std::isfinite(link.frequency)))
            throw std::invalid_argument(link.node + ": reaction3D inertia and frequency must be finite and positive");
        if (!(link.limit > 0 && link.limit <= 180))
            throw std::invalid_argument(link.node + ": reaction3D limit must be in (0, 180] degrees");
        if (!history.empty() &&
            (history[i].node != link.node || !finiteVector(history[i].angle) || !finiteVector(history[i].velocity)))
            throw std::invalid_argument(link.node + ": invalid reaction3D joint history, reset its state");
    }
}

void validateChain(const animation::Rig& rig, const std::string& model, std::span<const ReactionLink3D> links) {
    size_t parent = 0;
    for (size_t i = 0; i < links.size(); ++i) {
        const auto node = rig.resolve(links[i].node, model);
        const auto& tree = rig.hierarchy;
        if (i && !(tree.first[parent] < tree.first[node] && tree.first[node] < tree.end[parent]))
            throw std::invalid_argument(model + ": reaction3D " + links[i].node + " must descend from " +
                                        links[i - 1].node);
        parent = node;
    }
}

// Use the local direction of the chain, even on a leaning character. An
// impact below a joint should not lever the upper segments backwards.
double influence(const Batch& pivots, size_t count, size_t i, Vector arm) {
    if (count == 1)
        return 1;
    const auto axis = i + 1 < count ? pivots[i + 1] - pivots[i] : pivots[i] - pivots[i - 1];
    const auto squared = glm::dot(axis, axis);
    return squared > 1.e-12 ? glm::smoothstep(-.25, .6, glm::dot(axis, arm) / squared) : 1;
}

void accumulate(const Context& c, const std::string& actor, std::span<const ReactionLink3D> chain,
                std::span<const ReactionHit3D> hits, Batch& kicks) {
    const glm::dmat3 frame(c.world.matrix(actor));
    const double determinant = glm::determinant(frame);
    if (!std::isfinite(determinant) || determinant == 0)
        throw std::invalid_argument(actor + ": singular reaction3D model transform");
    const auto inverse = glm::inverse(frame);
    Batch pivots;
    for (size_t i = 0; i < chain.size(); ++i)
        pivots[i] = Vector(c.socket(actor, chain[i].node)[3]);
    for (size_t i = 0; i < chain.size(); ++i) {
        Vector torque(0);
        for (const auto& hit : hits) {
            const auto arm = Vector(hit.point) - pivots[i];
            torque += glm::cross(arm, Vector(hit.impulse)) * influence(pivots, chain.size(), i, arm);
        }
        // Torque is an axial vector. Preserve its world magnitude in the
        // artist's inertia units and reverse handedness on mirrored actors.
        const auto magnitude = glm::length(torque);
        if (magnitude == 0)
            continue;
        auto axis = glm::normalize(inverse * torque);
        if (determinant < 0)
            axis = -axis;
        kicks[i] = axis * glm::degrees(magnitude / chain[i].inertia);
        if (!finiteVector(kicks[i]))
            throw std::invalid_argument(chain[i].node + ": non-finite reaction3D torque");
    }
}
} // namespace

void Reaction3D::step(const Context& c, const std::string& actor, std::span<const ReactionLink3D> chain,
                      std::span<const ReactionHit3D> hits, double seconds) {
    validate(chain, hits, joints, seconds);
    const auto& mesh = c.world.get(actor).mesh;
    if (!mesh || mesh->model.starts_with("@"))
        throw std::invalid_argument(actor + ": reaction3D requires a glTF mesh");
    if (c.frozen) {
        seconds = 0;
        hits = {};
    }
    if (hits.empty() && joints.empty()) {
        constraints.clear();
        return;
    }
    if (!c.session_)
        throw std::logic_error("reaction3D requires an active session");
    auto& cache = c.session_->sockets;
    auto& assets = *c.session_->assets;
    validateChain(cache.rig(assets, mesh->model), mesh->model, chain);
    if (!mesh->lodModel.empty() && !mesh->lodModel.starts_with("@")) {
        const auto& lod = cache.rig(assets, mesh->lodModel);
        if (!lod.clips().empty())
            validateChain(lod, mesh->lodModel, chain);
    }
    Batch kicks;
    kicks.fill(Vector(0));
    if (!hits.empty())
        accumulate(c, actor, chain, hits, kicks);

    if (joints.empty()) {
        joints.reserve(chain.size());
        for (const auto& link : chain)
            joints.push_back({link.node});
    }
    constraints.clear();
    constraints.reserve(chain.size());
    bool active = false;
    // Descendant offsets are carried along by their parents. Only impacts
    // need socket positions. The return to rest needs no pose evaluation.
    for (size_t i = chain.size(); i-- > 0;) {
        const auto& link = chain[i];
        auto& joint = joints[i];
        const double omega = 2 * std::numbers::pi * link.frequency;
        const double t = omega * seconds;
        Vector angle = joint.angle, velocity = joint.velocity + kicks[i];
        const auto speed = glm::length(velocity);
        const auto maximum = 4 * link.limit * omega;
        if (kicks[i] != Vector(0) && speed > maximum)
            velocity *= maximum / speed;
        // Exact critically damped step. Saturate the visible rotation, not
        // the stored displacement, so subdividing a step follows the same arc.
        if (t > 80) {
            angle = velocity = Vector(0);
        } else {
            const auto u = velocity + omega * angle;
            const double decay = std::exp(-t);
            angle = (angle + u * seconds) * decay;
            velocity = (velocity - u * t) * decay;
        }
        joint.angle = angle;
        joint.velocity = velocity;
        const double radius = glm::length(angle);
        if (radius + glm::length(velocity) / omega < .001) {
            joint.angle = joint.velocity = Vector(0);
            continue;
        }
        active = true;
        if (radius < 1.e-7)
            continue;
        auto& rule = constraints.emplace_back();
        rule.type = "rotate";
        rule.node = link.node;
        rule.target = angle * (link.limit * std::tanh(radius / link.limit) / radius);
    }
    if (!active)
        joints.clear();
}
} // namespace ifscape
