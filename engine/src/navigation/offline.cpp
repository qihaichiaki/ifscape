#include "offline.hpp"
#include "internal.hpp"

namespace ifscape::navigation {
Json offline(const World& world, const Json& step) {
    keys(step, {"op", "settings", "links", "geometry", "blockers", "routes", "inspect"});
    Navigation3D map;
    const Json none = nullptr;
    bakeJson(map, world, step.value("settings", Json::object()), step.value("links", Json::array()),
             step.contains("geometry") ? step.at("geometry") : none, 0);
    Json output;
    output["map"] = map.save();
    if (step.contains("blockers")) {
        const auto& blockers = step.at("blockers");
        require(blockers.is_array() && blockers.size() <= maxObstacles, "invalid blocker array");
        for (const auto& block : blockers) {
            keys(block, {"id", "center", "size", "yaw"});
            map.block(block.at("id").get<std::string>(), point(block.at("center")), point(block.at("size")),
                      number(block, "yaw", 0));
        }
    }
    auto& results = output["routes"] = Json::array();
    if (step.contains("routes")) {
        const auto& routes = step.at("routes");
        require(routes.is_array() && routes.size() <= 64, "invalid route array");
        for (const auto& route : routes) {
            keys(route, {"from", "to"});
            results.push_back(map.path(point(route.at("from")), point(route.at("to"))).toJson());
        }
    }
    int first = 0, limit = 0;
    if (step.contains("inspect")) {
        const auto& inspect = step.at("inspect");
        if (inspect.is_boolean())
            limit = inspect.get<bool>() ? 1024 : 0;
        else {
            keys(inspect, {"first", "limit"});
            first = index(inspect.value("first", Json(0)), maxTiles * maxPolys);
            limit = index(inspect.value("limit", Json(1024)), maxPolys);
        }
    }
    output["inspection"] = map.inspect(first, limit);
    return output;
}
} // namespace ifscape::navigation
