#include "ifscape/ifscape.hpp"
#include "animation/rig.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
bool finite(Vec3 v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}
bool close(const Mat4& a, const Mat4& b) {
    for (int i = 0; i < 4; ++i) {
        const auto v = glm::dvec3(a[i]), w = glm::dvec3(b[i]);
        const auto tolerance = i == 3 ? 2.e-5 + 2.e-6 * glm::length(w) : 4.e-5 * glm::length(w);
        if (!(glm::distance(v, w) <= tolerance))
            return false;
    }
    return true;
}
Transform relativePose(const Entity& object, const Mat4& from, const Mat4& to) {
    // Keep signed TRS when representable. An arbitrary affine transform
    // (e.g. non-uniform parent scale followed by a rotation) may shear.
    const auto frame = glm::dmat4(to);
    if (glm::determinant(frame) == 0)
        throw std::invalid_argument(object.id + ": singular attachment frame");
    const auto local = glm::inverse(frame) * glm::dmat4(from);
    Transform result;
    result.position = local[3];
    glm::dmat3 r(local);
    for (int i = 0; i < 3; ++i) {
        const auto length = std::copysign(glm::length(r[i]), object.scale[i]);
        if (!std::isfinite(length) || length == 0)
            throw std::invalid_argument(object.id + ": cannot preserve a singular transform");
        result.scale[i] = static_cast<float>(length);
        r[i] /= length;
    }
    if (glm::determinant(r) < 0) {
        r[0] = -r[0];
        result.scale.x = -result.scale.x;
    }
    // Transform::matrix applies Rx, Ry, Rz in this order. Near vertical,
    // choose zero roll and recover the joint angle from the other axes.
    const auto horizontal = std::hypot(r[0][0], r[0][1]);
    const double y = std::atan2(-r[0][2], horizontal);
    const double x =
        horizontal > 1.e-6 ? std::atan2(r[1][2], r[2][2]) : std::atan2(std::copysign(1., y) * r[1][0], r[1][1]);
    const double z = horizontal > 1.e-6 ? std::atan2(r[0][1], r[0][0]) : 0;
    result.rotation = glm::degrees(glm::dvec3(x, y, z));
    if (!close(to * result.matrix(), from))
        throw std::invalid_argument(object.id + ": cannot preserve world transform (shear or singular scale)");
    return result;
}
} // namespace

Mat4 World::nodeFrame(const Entity& object, const Entity& owner) const {
    const auto cache = sockets_.lock();
    const auto assets = media_.lock();
    if (!cache || !assets)
        throw std::invalid_argument(object.id + ": parentNode requires a mounted scene");
    try {
        return cache->attachment(*assets, owner, object.parentNode);
    } catch (const std::exception& e) {
        throw std::invalid_argument(object.id + ": parentNode '" + object.parentNode + "' on '" + owner.id + "' (" +
                                    owner.mesh->model + "): " + e.what());
    }
}

Mat4 World::spatial(const Entity& object, bool unmounted) const {
    // Iterative even for nested attachments. A standalone decoded World
    // can verify structure before its project media are mounted.
    const Entity* e = &object;
    Mat4 result = object.matrix();
    size_t depth = 0;
    while (!e->parent.empty()) {
        if (++depth >= objects_.size() || e->parent == object.id)
            throw std::invalid_argument("cyclic parent for " + object.id);
        const auto& owner = get(e->parent);
        if (!e->parentNode.empty()) {
            if (!owner.mesh || owner.mesh->model.empty() || owner.mesh->model.starts_with("@") ||
                !owner.mesh->instances.empty() || e->parentNode.find('\0') != std::string::npos || e->parentNode == "*")
                throw std::invalid_argument(e->id + ": parentNode '" + e->parentNode +
                                            "' needs a single glTF mesh on '" + owner.id + "'");
            if (!unmounted)
                result = nodeFrame(*e, owner) * result;
        }
        result = owner.matrix() * result;
        e = &owner;
    }
    if (!e->parentNode.empty())
        throw std::invalid_argument(e->id + ": parentNode requires a parent");
    return result;
}

void World::attach3D(const std::string& id, std::string parent, std::string node, std::optional<Transform> local) {
    auto& object = get(id);
    if (object.body2d || object.body3d)
        throw std::invalid_argument(id + ": physics requires a root entity");
    if (parent.empty() || node.empty())
        throw std::invalid_argument(id + ": attach3D needs a parent and a glTF node");
    // Resolve and verify the complete proposed hierarchy before modifying
    // either the local transform or the lifetime dependency.
    Entity proposal;
    proposal.id = id;
    proposal.parent = std::move(parent);
    proposal.parentNode = std::move(node);
    const auto frame = spatial(proposal, false);
    const auto pose = local ? *local : relativePose(object, matrix(id), frame);
    if (!finite(pose.position) || !finite(pose.rotation) || !finite(pose.scale))
        throw std::invalid_argument(id + ": non-finite attachment transform");
    object.parent.swap(proposal.parent);
    object.parentNode.swap(proposal.parentNode);
    static_cast<Transform&>(object) = pose;
}

void World::detach3D(const std::string& id) {
    auto& object = get(id);
    if (object.parent.empty())
        return;
    const auto pose = relativePose(object, matrix(id), Mat4(1));
    object.parent.clear();
    object.parentNode.clear();
    static_cast<Transform&>(object) = pose;
}
} // namespace ifscape
