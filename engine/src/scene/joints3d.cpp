#include <ifscape/ifscape.hpp>
#include <algorithm>
#include <cmath>
#include <set>
#include <stdexcept>

namespace ifscape {
namespace {
void require(bool condition, const char* message) {
    if (!condition)
        throw std::invalid_argument(message);
}
float number(const Json& value) {
    require(value.is_number(), "expected a number");
    return value.get<float>();
}
Vec3 vector(const Json& value) {
    require(value.is_array() && value.size() == 3, "expected an XYZ vector");
    return {number(value[0]), number(value[1]), number(value[2])};
}
bool finite(Vec3 v) {
    return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z);
}
bool driven(const Joint3D& j) {
    return j.type == "hinge" || j.type == "slider";
}
void parameters(const Joint3D& j) {
    require(j.type == "fixed" || j.type == "ball" || driven(j), "expected fixed, ball, hinge or slider");
    require(!j.a.empty() && !j.b.empty() && j.a != j.b, "expected two distinct body IDs");
    require(finite(j.anchor), "non-finite anchor");
    const auto square = glm::dot(j.axis, j.axis);
    require(std::isfinite(square) && square > 1.e-12f, "expected a finite nonzero axis");
    require(driven(j) || (!j.limits && !j.motor && j.axis == Vec3(0, 1, 0)),
            "only hinge and slider use an axis, limits or motor");
    if (j.limits) {
        const auto lo = j.limits->x, hi = j.limits->y;
        require(std::isfinite(lo) && std::isfinite(hi) && lo <= 0 && hi >= 0 && lo < hi, "limits must span zero");
        require(j.type != "hinge" || (lo >= -180 && hi <= 180), "hinge limits outside -180..180 degrees");
    }
    if (j.motor)
        require(std::isfinite(j.motor->speed) && j.motor->maxForce > 0 && std::isfinite(j.motor->maxForce),
                "expected finite motor speed and positive maxForce");
    require(j.breakForce >= 0 && j.breakTorque >= 0 && std::isfinite(j.breakForce) && std::isfinite(j.breakTorque),
            "invalid breakForce or breakTorque");
}
Json xyz(Vec3 v) {
    return {v.x, v.y, v.z};
}
} // namespace

bool Joint3D::sameFrame(const Joint3D& rhs) const {
    return a == rhs.a && b == rhs.b && type == rhs.type && anchor == rhs.anchor && axis == rhs.axis &&
           collide == rhs.collide && enabled == rhs.enabled;
}
Joint3D Joint3D::fromJson(const Json& value) {
    require(value.is_object(), "expected a joint definition");
    for (const auto& [key, field] : value.items())
        if (key != "a" && key != "b" && key != "type" && key != "anchor" && key != "axis" && key != "limits" &&
            key != "motor" && key != "collide" && key != "enabled" && key != "breakForce" && key != "breakTorque")
            throw std::invalid_argument("unknown joint field: " + key);
    Joint3D j;
    j.type = value.at("type").get<std::string>();
    j.a = value.at("a").get<std::string>();
    j.b = value.at("b").get<std::string>();
    j.anchor = vector(value.at("anchor"));
    if (value.contains("axis")) {
        require(driven(j), "only hinge and slider accept an axis");
        j.axis = vector(value.at("axis"));
    }
    if (value.contains("limits")) {
        const auto& limits = value.at("limits");
        require(limits.is_array() && limits.size() == 2, "expected two joint limits");
        j.limits = Vec2(number(limits[0]), number(limits[1]));
    }
    if (value.contains("motor")) {
        const auto& m = value.at("motor");
        require(m.is_object() && m.size() == 2, "expected a joint motor with speed and maxForce");
        j.motor = Motor{number(m.at("speed")), number(m.at("maxForce"))};
    }
    j.collide = value.value("collide", false);
    j.enabled = value.value("enabled", true);
    if (value.contains("breakForce"))
        j.breakForce = number(value.at("breakForce"));
    if (value.contains("breakTorque"))
        j.breakTorque = number(value.at("breakTorque"));
    parameters(j);
    return j;
}
Json Joint3D::toJson(bool withState) const {
    Json result = {{"type", type},
                   {"a", a},
                   {"b", b},
                   {"anchor", xyz(anchor)},
                   {"collide", collide},
                   {"enabled", enabled},
                   {"breakForce", breakForce},
                   {"breakTorque", breakTorque}};
    if (driven(*this))
        result["axis"] = xyz(axis);
    if (limits)
        result["limits"] = {limits->x, limits->y};
    if (motor)
        result["motor"] = {{"speed", motor->speed}, {"maxForce", motor->maxForce}};
    if (withState) {
        result["active"] = state.active;
        result["broken"] = state.broken;
        result["force"] = xyz(state.force);
        result["torque"] = xyz(state.torque);
        if (state.active || state.broken) {
            result["worldAnchor"] = xyz(state.worldAnchor);
            result["worldAnchorB"] = xyz(state.worldAnchorB);
            if (driven(*this))
                result["worldAxis"] = xyz(state.worldAxis);
        }
        if (type == "hinge")
            result["angle"] = state.angle;
        if (type == "slider")
            result["translation"] = state.translation;
    }
    return result;
}
void World::validateJoint(const std::string& id, const Joint3D& joint) const {
    bool dynamic = false;
    for (const auto* endpoint : {&joint.a, &joint.b}) {
        const auto it = objects_.find(*endpoint);
        if (it == objects_.end() || !it->second.body3d || !it->second.parent.empty() || it->second.body3d->sensor)
            throw std::invalid_argument("joint '" + id + "': expected root body3d without sensor on '" + *endpoint +
                                        "'");
        const auto& body = *it->second.body3d;
        if (body.type != "dynamic")
            continue;
        if (body.lockRotation)
            throw std::invalid_argument("joint '" + id + "': unlock rotation on '" + *endpoint + "'");
        dynamic = true;
    }
    if (!dynamic)
        throw std::invalid_argument("joint '" + id + "': need at least one dynamic body");
}
void World::setJoint3D(const std::string& id, std::optional<Joint3D> joint) {
    require(!id.empty(), "empty joint ID");
    if (!joint) {
        joints_.erase(id);
        return;
    }
    auto& j = *joint;
    parameters(j);
    validateJoint(id, j);
    const auto it = joints_.find(id);
    if (it != joints_.end() && it->second.sameFrame(j))
        j.state = it->second.state;
    else {
        if (it == joints_.end() || it->second.a != j.a || it->second.b != j.b)
            for (const auto& [otherId, other] : joints_)
                if (otherId != id && std::minmax(other.a, other.b) == std::minmax(j.a, j.b))
                    throw std::invalid_argument("bodies already connected by '" + otherId + "'");
        j.state = {};
        j.state.instance = nextInstance_++;
    }
    joints_.insert_or_assign(id, std::move(j));
}
void World::loadJoints(const Json& source) {
    require(source.is_array(), "expected joints3d array");
    std::set<std::pair<std::string, std::string>> connected;
    for (auto item : source) {
        const auto id = item.at("id").get<std::string>();
        require(!id.empty(), "empty joint ID");
        item.erase("id");
        try {
            auto j = Joint3D::fromJson(item);
            require(connected.insert(std::minmax(j.a, j.b)).second, "bodies already connected");
            j.state.instance = nextInstance_++;
            require(joints_.emplace(id, std::move(j)).second, "duplicate joint ID");
        } catch (const std::exception& e) {
            throw std::invalid_argument("joint '" + id + "': " + e.what());
        }
    }
}
} // namespace ifscape
