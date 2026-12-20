#include <ifscape/ifscape.hpp>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
bool finite(Vec3 v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}
Json xyz(Vec3 v) {
    return {v.x, v.y, v.z};
}
} // namespace
void World::accumulate3D(const std::string& id, Vec3 force, Vec3 torque, std::optional<Vec3> point) {
    const auto& entity = get(id);
    if (!entity.body3d || entity.body3d->type != "dynamic")
        throw std::invalid_argument(id + ": loads require a dynamic body3d");
    const auto& body = *entity.body3d;
    if (!finite(force) || !finite(torque) || (point && !finite(*point)))
        throw std::invalid_argument(id + ": non-finite 3D force, torque or point");
    if (body.lockRotation && torque != Vec3(0))
        throw std::invalid_argument(id + ": torque requires lockRotation=false");
    if (point && !body.lockRotation) {
        const auto center = entity.position + body.displacement(entity.rotation);
        torque += glm::cross(*point - center, force);
    }
    auto it = loads_.find(id);
    if (it != loads_.end() && it->second.instance == entity.instance) {
        force += it->second.force;
        torque += it->second.torque;
    }
    if (!finite(force) || !finite(torque))
        throw std::invalid_argument(id + ": accumulated 3D load outside finite range");
    loads_.insert_or_assign(id, Load3D{entity.instance, force, torque});
}
void World::force3D(const std::string& id, Vec3 force, std::optional<Vec3> point) {
    accumulate3D(id, force, Vec3(0), point);
}
void World::impulse3D(const std::string& id, Vec3 impulse, std::optional<Vec3> point) {
    // The solver integrates external forces once per fixed tick. Convert
    // the impulse here, before gravity, damping, contacts and joints.
    accumulate3D(id, impulse / dt, Vec3(0), point);
}
void World::torque3D(const std::string& id, Vec3 torque) {
    accumulate3D(id, Vec3(0), torque, {});
}
void World::angularImpulse3D(const std::string& id, Vec3 impulse) {
    accumulate3D(id, Vec3(0), impulse / dt, {});
}
Json Contact::toJson() const {
    Json value = {{"a", a}, {"b", b}, {"sensor", sensor}};
    if (spatial) {
        value["began"] = began;
        value["points"] = points;
        if (points) {
            value["point"] = xyz(point);
            value["normal"] = xyz(normal);
            value["depth"] = depth;
            value["closingSpeed"] = closingSpeed;
            value["slidingSpeed"] = slidingSpeed;
        }
    }
    return value;
}
} // namespace ifscape
