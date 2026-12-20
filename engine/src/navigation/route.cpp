#include "internal.hpp"
#include <limits>

namespace ifscape {
namespace {
using namespace navigation;
constexpr float infinity = std::numeric_limits<float>::infinity();

// Tile-cache contours can span several steps or a long incline. Select the
// floor by its original heightfield, even when two storeys share an XZ point.
void floorHeight(const Data& data, const std::vector<Tile>& tiles, const dtMeshTile* tile, Vec3& p) {
    const size_t id = tile->header->userId;
    const auto& layer = data.layers[id];
    const Vec3 lo = data.lower(layer);
    const auto& s = data.settings;
    const float u = (p.x - lo.x) / s.cell, v = (p.z - lo.z) / s.cell;
    const int col = std::clamp(int(std::floor(u)), 0, side - 1);
    const int row = std::clamp(int(std::floor(v)), 0, side - 1);
    const int index = col + row * side;
    if (layer.heights[index] != empty && !tiles[id].blocked[index]) {
        p.y = lo.y + layer.heights[index] * s.cellHeight;
        return;
    }
    float distance = infinity;
    for (int z = std::max(0, row - 1); z <= std::min(side - 1, row + 1); ++z)
        for (int x = std::max(0, col - 1); x <= std::min(side - 1, col + 1); ++x) {
            const int i = x + z * side;
            if (layer.heights[i] == empty || tiles[id].blocked[i])
                continue;
            const float xOffset = x + .5f - u, zOffset = z + .5f - v, d = xOffset * xOffset + zOffset * zOffset;
            if (d < distance) {
                distance = d;
                p.y = lo.y + layer.heights[i] * s.cellHeight;
            }
        }
}

struct Nearest final : dtPolyQuery {
    const Data& data;
    const std::vector<Tile>& tiles;
    const dtNavMeshQuery& query;
    Vec3 origin;
    float horizontal, vertical, distance = infinity;
    Location found;
    Nearest(const Data& d, const std::vector<Tile>& t, const dtNavMeshQuery& q, Vec3 from, float h, float v)
        : data(d), tiles(t), query(q), origin(from), horizontal(h), vertical(v) {}
    void process(const dtMeshTile* tile, dtPoly**, dtPolyRef* refs, int count) override {
        for (int i = 0; i < count; ++i) {
            Vec3 p{0};
            check(query.closestPointOnPoly(refs[i], &origin.x, &p.x, nullptr), "nearest point");
            const Vec2 delta = flat(p - origin);
            const float planar = glm::dot(delta, delta);
            if (planar > horizontal * horizontal || planar >= distance)
                continue;
            floorHeight(data, tiles, tile, p);
            const float rise = p.y - origin.y;
            const float d = planar + rise * rise;
            if (std::abs(rise) <= vertical && d < distance) {
                found = {p, refs[i]};
                distance = d;
            }
        }
    }
};
bool limited(dtStatus status) {
    return dtStatusDetail(status, DT_OUT_OF_NODES) || dtStatusDetail(status, DT_BUFFER_TOO_SMALL);
}
struct Crossing {
    Location entry, exit;
    float cost;
    const std::string* id;
};
struct State {
    int previous = -1;
    float cost = infinity;
    bool visited = false;
};
} // namespace

const char* navStatus(NavStatus3D status) {
    switch (status) {
    case NavStatus3D::ready:
        return "ready";
    case NavStatus3D::partial:
        return "partial";
    case NavStatus3D::offMesh:
        return "offMesh";
    case NavStatus3D::limit:
        return "limit";
    case NavStatus3D::arrived:
        return "arrived";
    case NavStatus3D::link:
        return "link";
    }
    return "offMesh";
}
Json NavPath3D::toJson() const {
    Json corners = Json::array();
    for (const auto& p : points) {
        Json entry = {{"position", vector(p.position)}};
        if (!p.link.empty()) {
            entry["link"] = p.link;
            entry["exit"] = p.exit;
        }
        corners.push_back(std::move(entry));
    }
    return {{"status", navStatus(status)},
            {"length", length},
            {"cost", cost},
            {"revision", revision},
            {"points", std::move(corners)}};
}

Location Navigation3D::Impl::locate(Vec3 point, float horizontal, float vertical) const {
    coordinate(point);
    require(horizontal >= 0 && horizontal <= 64 && vertical >= 0 && vertical <= 256, "invalid projection extent");
    Nearest nearest(data, tiles, query, point, horizontal, vertical);
    const Vec3 extent{horizontal, vertical + 254 * data.settings.cellHeight, horizontal};
    check(query.queryPolygons(&point.x, &extent.x, &filter, &nearest), "nearest polygons");
    return nearest.found;
}
Location Navigation3D::Impl::project(Vec3 point) const {
    const auto& s = data.settings;
    return locate(point, std::max(.65f, s.radius + 2 * s.cell), std::max(.65f, s.stepHeight + 2 * s.cellHeight));
}
std::optional<Vec3> Navigation3D::nearest(Vec3 point, float horizontal, float vertical) const {
    const auto location = map().locate(point, horizontal, vertical);
    if (!location.ref)
        return std::nullopt;
    return location.position;
}

bool Navigation3D::Impl::visible(Vec3 feet, Vec3 target) const {
    const auto& s = data.settings;
    const auto from = locate(feet, std::min(s.radius, 2 * s.cell), s.stepHeight + 2 * s.cellHeight);
    if (!from.ref)
        return false;
    dtRaycastHit hit{};
    hit.path = scratch.corridor.data();
    hit.maxPath = int(scratch.corridor.size());
    const auto status = query.raycast(from.ref, &from.position.x, &target.x, &filter, 0, &hit);
    if (dtStatusFailed(status) || limited(status) || !hit.pathCount || hit.t < 1.f)
        return false;
    // Detour casts in XZ. A line under a balcony must not skip the staircase
    // to a point on top of it. Compare the actual layer at the reached end.
    const dtMeshTile* tile = nullptr;
    const dtPoly* poly = nullptr;
    if (dtStatusFailed(mesh.getTileAndPolyByRef(hit.path[hit.pathCount - 1], &tile, &poly)))
        return false;
    Vec3 landed{target.x, infinity, target.z};
    floorHeight(data, tiles, tile, landed);
    return std::abs(landed.y - target.y) <= s.stepHeight + 2 * s.cellHeight;
}

NavPath3D Navigation3D::Impl::walk(Location from, Location to) const {
    NavPath3D route;
    route.revision = version;
    if (!from.ref || !to.ref)
        return route;
    auto& [corridor, refs, corners, crossings, revision] = scratch;
    int count = 0;
    const auto status = query.findPath(from.ref, to.ref, &from.position.x, &to.position.x, &filter, corridor.data(),
                                       &count, maxCorners);
    check(status, "corridor search");
    if (!count || limited(status)) {
        route.status = NavStatus3D::limit;
        return route;
    }
    route.status = NavStatus3D::ready;
    if (dtStatusDetail(status, DT_PARTIAL_RESULT) || corridor[count - 1] != to.ref) {
        route.status = NavStatus3D::partial;
        Vec3 end{0};
        to.ref = corridor[count - 1];
        check(query.closestPointOnPoly(to.ref, &to.position.x, &end.x, nullptr), "reachable edge");
        to.position = end;
    }
    int n = 0;
    const auto funnel = query.findStraightPath(&from.position.x, &to.position.x, corridor.data(), count, corners.data(),
                                               nullptr, refs.data(), &n, maxCorners);
    check(funnel, "straight path");
    if (!n || limited(funnel)) {
        route.status = NavStatus3D::limit;
        return route;
    }
    route.points.reserve(n);
    for (int i = 0; i < n; ++i) {
        Vec3 p{corners[3 * i], corners[3 * i + 1], corners[3 * i + 2]};
        const dtMeshTile* tile = nullptr;
        const dtPoly* poly = nullptr;
        check(mesh.getTileAndPolyByRef(refs[i] ? refs[i] : to.ref, &tile, &poly), "corner tile");
        floorHeight(data, tiles, tile, p);
        if (i)
            route.length += glm::distance(route.points.back().position, p);
        route.points.push_back({p, {}, false});
    }
    route.cost = route.length;
    return route;
}

NavPath3D Navigation3D::Impl::search(Vec3 start, Vec3 goal) const {
    const Location origin = project(start), target = project(goal);
    if (!origin.ref || !target.ref || links.empty())
        return walk(origin, target);

    // Explicit crossings can span non-neighbouring tiles and change state
    // without remeshing. Dijkstra visits the start and each directed exit.
    std::array<Crossing, maxLinks * 2 + 1> edges;
    edges[0] = {{}, origin, 0, nullptr};
    int count = 1;
    for (const auto& link : links)
        if (link.enabled) {
            const auto a = locate(link.from, .01f, .1f), b = locate(link.to, .01f, .1f);
            if (!a.ref || !b.ref)
                continue;
            const float cost = link.cost > 0 ? link.cost : glm::distance(a.position, b.position);
            edges[count++] = {a, b, cost, &link.id};
            if (link.bidirectional)
                edges[count++] = {b, a, cost, &link.id};
        }
    if (count == 1)
        return walk(origin, target);
    if (scratch.revision != version) {
        scratch.crossings.fill(-1.f);
        scratch.revision = version;
    }
    std::array<State, maxLinks * 2 + 1> states{};
    states[0].cost = 0;
    float best = infinity, nearest = infinity;
    int finish = 0;
    NavPath3D last;
    last.status = NavStatus3D::limit;
    last.revision = version;
    for (;;) {
        int i = -1;
        float low = best;
        for (int j = 0; j < count; ++j) {
            if (!states[j].visited && states[j].cost < low) {
                low = states[j].cost;
                i = j;
            }
        }
        if (i < 0)
            break;
        states[i].visited = true;
        const Location here = edges[i].exit;
        auto end = walk(here, target);
        if (end.status == NavStatus3D::ready && low + end.cost < best) {
            best = low + end.cost;
            last = std::move(end);
            finish = i;
        } else if (best == infinity && end.status == NavStatus3D::partial) {
            const float gap = glm::distance(end.points.back().position, target.position);
            if (gap < nearest) {
                nearest = gap;
                last = std::move(end);
                finish = i;
            }
        }
        for (int j = 1; j < count; ++j) {
            auto& state = states[j];
            const auto& link = edges[j];
            if (state.visited || edges[i].id == link.id)
                continue;
            const float minCost = low + link.cost + glm::distance(here.position, link.entry.position);
            if (minCost >= best || minCost >= state.cost)
                continue;
            float first = -1.f;
            auto& cost = i ? scratch.crossings[(i - 1) * maxLinks * 2 + j - 1] : first;
            if (cost < 0) {
                const auto leg = walk(here, link.entry);
                cost = leg.status == NavStatus3D::ready ? leg.cost : infinity;
            }
            if (low + cost + link.cost < state.cost) {
                state.cost = low + cost + link.cost;
                state.previous = i;
            }
        }
    }
    if (!finish)
        return last;
    std::vector<int> sequence;
    for (int i = finish; i > 0; i = states[i].previous)
        sequence.push_back(i);
    NavPath3D route;
    route.revision = version;
    route.status = last.status;
    Location here = origin;
    const auto append = [&](const NavPath3D& leg) {
        route.cost += leg.cost;
        route.length += leg.length;
        for (size_t i = route.points.empty() ? 0 : 1; i < leg.points.size(); ++i)
            route.points.push_back(leg.points[i]);
    };
    for (auto i = sequence.rbegin(); i != sequence.rend(); ++i) {
        const auto& link = edges[*i];
        const auto leg = walk(here, link.entry);
        if (leg.status != NavStatus3D::ready || route.points.size() + leg.points.size() + 2 > maxCorners) {
            last.points.clear();
            last.status = NavStatus3D::limit;
            last.cost = last.length = 0;
            return last;
        }
        append(leg);
        if (route.points.back().exit)
            route.points.push_back({link.entry.position, {}, false});
        route.points.back().link = *link.id;
        route.points.push_back({link.exit.position, *link.id, true});
        route.length += glm::distance(link.entry.position, link.exit.position);
        route.cost += link.cost;
        here = link.exit;
    }
    append(last);
    if (route.points.size() > maxCorners) {
        route.points.clear();
        route.status = NavStatus3D::limit;
        route.cost = route.length = 0;
    }
    return route;
}
NavPath3D Navigation3D::path(Vec3 start, Vec3 goal) const {
    return map().search(start, goal);
}
} // namespace ifscape
