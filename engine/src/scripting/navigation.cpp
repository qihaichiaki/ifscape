#include "navigation.hpp"
#include "assets/assets.hpp"
#include "navigation/internal.hpp"

namespace ifscape::script3d {
using namespace ifscape::navigation;

Navigation::Entry& Navigation::get(const std::string& id) {
    const auto it = entries_.find(id);
    require(it != entries_.end(), "unknown map");
    return it->second;
}

template <class F> uint64_t Navigation::define(const std::string& id, F fill) {
    name(id);
    require(entries_.contains(id) || entries_.size() < 4, "Lua map budget exceeded");
    auto [it, inserted] = entries_.try_emplace(id);
    auto& entry = it->second;
    try {
        fill(entry.map);
    } catch (...) {
        if (inserted)
            entries_.erase(it);
        throw;
    }
    entry.agents.clear();
    return entry.map.revision();
}

uint64_t Navigation::bake(const std::string& id, const World& world, const Json& options, const Json& links,
                          const Json& geometry) {
    const auto settings = readSettings(options);
    const auto crossings = readLinks(links.is_object() && links.empty() ? Json::array() : links);
    std::vector<Vec3> vertices;
    std::vector<uint32_t> indices;
    if (!geometry.is_null()) {
        keys(geometry, {"vertices", "indices"});
        const auto& points = geometry.at("vertices");
        const auto& faces = geometry.at("indices");
        require(points.is_array() && points.size() <= maxTriangles * 3 && faces.is_array() &&
                    faces.size() <= maxTriangles * 3 && faces.size() % 3 == 0,
                "invalid ground geometry");
        vertices.reserve(points.size());
        indices.reserve(faces.size());
        for (const auto& p : points)
            vertices.push_back(point(p));
        for (const auto& v : faces) {
            const int n = navigation::index(v, int(vertices.size()));
            require(n > 0, "Lua triangle indices start at one");
            indices.push_back(uint32_t(n - 1));
        }
    }
    return define(id, [&](Navigation3D& map) { map.bake(world, settings, crossings, {vertices, indices}); });
}
uint64_t Navigation::load(const std::string& id, const Json& data) {
    return define(id, [&](Navigation3D& map) { map.load(data); });
}
uint64_t Navigation::loadAsset(const std::string& id, Assets& store, const std::string& path) {
    return define(id, [&](Navigation3D& map) { map.loadBytes(store.bytes(path, navigation::maxBytes)); });
}
Navigation3D& Navigation::map(const std::string& id) {
    return get(id).map;
}
uint64_t Navigation::block(const std::string& id, const std::string& key, const Json& shape) {
    auto& nav = map(id);
    name(key);
    if (shape.is_null())
        nav.unblock(key);
    else {
        keys(shape, {"center", "size", "yaw"});
        nav.block(key, point(shape.at("center")), point(shape.at("size")), number(shape, "yaw", 0));
    }
    return nav.revision();
}
Json Navigation::nearest(const std::string& id, const Json& location, float horizontal, float vertical) {
    const auto p = map(id).nearest(point(location), horizontal, vertical);
    return p ? vector(*p) : Json(nullptr);
}
Json Navigation::path(const std::string& id, const Json& from, const Json& to) {
    return map(id).path(point(from), point(to)).toJson();
}
Json Navigation::steer(const std::string& id, const std::string& agent, const Json& state, const Json& goal,
                       const Json& options, const Json& neighbors) {
    auto& entry = get(id);
    name(agent);
    require(entry.agents.contains(agent) || entry.agents.size() < 256, "Lua agent budget exceeded");
    Character3D actor;
    actor.feet = point(state.at("feet"));
    if (state.contains("velocity"))
        actor.velocity = point(state.at("velocity"));
    keys(options, {"speed", "stopDistance", "repathDistance", "horizon"});
    NavOptions3D tuning;
    tuning.speed = number(options, "speed", tuning.speed);
    tuning.stopDistance = number(options, "stopDistance", tuning.stopDistance);
    tuning.repathDistance = number(options, "repathDistance", tuning.repathDistance);
    tuning.horizon = number(options, "horizon", tuning.horizon);
    require((neighbors.is_array() || (neighbors.is_object() && neighbors.empty())) && neighbors.size() <= 4096,
            "expected a neighbor array");
    std::vector<NavNeighbor3D> crowd;
    crowd.reserve(neighbors.size());
    for (const auto& other : neighbors) {
        auto& n = crowd.emplace_back();
        n.feet = point(other.at("feet"));
        if (other.contains("velocity"))
            n.velocity = point(other.at("velocity"));
        n.radius = number(other, "radius", entry.map.settings().radius);
        n.height = number(other, "height", entry.map.settings().height);
    }
    return entry.agents[agent].steer(entry.map, actor, point(goal), tuning, crowd).toJson();
}
bool Navigation::reset(const std::string& id, const std::string& agent) {
    return get(id).agents.erase(agent) != 0;
}
} // namespace ifscape::script3d
