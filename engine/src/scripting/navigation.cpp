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
    return define(id, [&](Navigation3D& map) {
        bakeJson(map, world, options, links.is_object() && links.empty() ? Json::array() : links, geometry, 1);
    });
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
NavStep3D Navigation::steer(const std::string& id, const std::string& agent, const Character3D& actor, Vec3 goal,
                            const NavOptions3D& options, std::span<const NavNeighbor3D> neighbors) {
    auto& entry = get(id);
    name(agent);
    require(entry.agents.contains(agent) || entry.agents.size() < maxAgents, "Lua agent budget exceeded");
    return entry.agents[agent].steer(entry.map, actor, goal, options, neighbors);
}
std::vector<NavStep3D> Navigation::steer(const std::string& id, std::span<const Request> requests) {
    auto& entry = get(id);
    const auto& profile = entry.map.settings();
    // Reject malformed groups before advancing any cached corridors.
    std::vector<std::string_view> ids;
    std::vector<NavNeighbor3D> snapshot;
    ids.reserve(requests.size());
    snapshot.reserve(requests.size());
    size_t total = entry.agents.size();
    for (const auto& request : requests) {
        name(request.id);
        steering(request.feet, request.velocity, request.goal, request.options);
        total += !entry.agents.contains(request.id);
        ids.emplace_back(request.id);
        snapshot.push_back({request.feet, request.velocity, profile.radius, profile.height});
    }
    std::sort(ids.begin(), ids.end());
    const auto duplicate = std::adjacent_find(ids.begin(), ids.end());
    if (duplicate != ids.end())
        throw std::invalid_argument("navSteer3D received duplicate agent " + std::string(*duplicate));
    require(total <= maxAgents, "Lua agent budget exceeded");
    std::vector<NavStep3D> result;
    result.reserve(requests.size());
    Character3D actor;
    for (const auto& request : requests) {
        actor.feet = request.feet;
        actor.velocity = request.velocity;
        result.push_back(entry.agents[request.id].steer(entry.map, actor, request.goal, request.options, snapshot));
    }
    return result;
}
bool Navigation::reset(const std::string& id, const std::string& agent) {
    return get(id).agents.erase(agent) != 0;
}
} // namespace ifscape::script3d
