#include "internal.hpp"
#include <DetourNavMeshBuilder.h>
#include <DetourTileCacheBuilder.h>

namespace ifscape {
namespace {
using namespace navigation;
constexpr int meshBudget = 24 * 1024 * 1024;
struct Workspace {
    dtTileCacheAlloc alloc;
    dtTileCacheContourSet* contours = dtAllocTileCacheContourSet(&alloc);
    dtTileCachePolyMesh* poly = dtAllocTileCachePolyMesh(&alloc);
    ~Workspace() {
        if (poly)
            dtFreeTileCachePolyMesh(&alloc, poly);
        if (contours)
            dtFreeTileCacheContourSet(&alloc, contours);
    }
};

bool touches(const Data& data, const Layer& layer, const Block& block) {
    const Vec3 lo = data.lower(layer);
    const auto& s = data.settings;
    const float reach = .5f * (block.size.x + block.size.z) + s.radius + s.cell;
    const float top = lo.y + 254 * s.cellHeight + s.height;
    return block.center.x + reach >= lo.x && block.center.x - reach <= lo.x + side * s.cell &&
           block.center.z + reach >= lo.z && block.center.z - reach <= lo.z + side * s.cell &&
           block.center.y + block.size.y * .5f >= lo.y - s.cellHeight && block.center.y - block.size.y * .5f <= top;
}

Grid obstacleMask(const Data& data, const Layer& layer, const Blocks& blockers) {
    Grid result{};
    const Vec3 base = data.lower(layer);
    const auto& s = data.settings;
    for (const auto& [id, b] : blockers) {
        if (!touches(data, layer, b))
            continue;
        const float angle = glm::radians(b.yaw), cs = std::cos(angle), sn = std::sin(angle);
        const Vec3 half = b.size * .5f;
        // Navigation stores foot positions. Expand below overhanging obstacles
        // by standing height, and around rounded corners by the body radius.
        const float radius = s.radius + .6f * s.cell;
        for (int i = 0; i < cells; ++i) {
            if (layer.heights[i] == empty || result[i])
                continue;
            const float y = base.y + layer.heights[i] * s.cellHeight;
            if (y + s.height < b.center.y - half.y - .5f * s.cellHeight || y > b.center.y + half.y + .5f * s.cellHeight)
                continue;
            const float x = base.x + (i % side + .5f) * s.cell - b.center.x;
            const float z = base.z + (i / side + .5f) * s.cell - b.center.z;
            const float u = std::max(0.f, std::abs(cs * x - sn * z) - half.x);
            const float v = std::max(0.f, std::abs(sn * x + cs * z) - half.z);
            if (u * u + v * v <= radius * radius)
                result[i] = 1;
        }
    }
    return result;
}

Tile buildTile(const Data& data, int id, Grid blocked) {
    const auto& s = data.settings;
    const auto& layer = data.layers[id];
    Tile tile;
    tile.blocked = blocked;
    Grid heights = layer.heights, connections = layer.connections, areas{}, regs{};
    int top = -1;
    for (int i = 0; i < cells; ++i) {
        if (blocked[i] || heights[i] == empty)
            continue;
        areas[i] = DT_TILECACHE_WALKABLE_AREA;
        top = std::max(top, int(heights[i]));
    }
    if (top < 0)
        return tile;
    dtTileCacheLayerHeader header{};
    header.width = header.height = side;
    dtTileCacheLayer field{&header, 0, heights.data(), areas.data(), connections.data(), regs.data()};
    Workspace work;
    require(work.poly && work.contours, "tile allocation");
    const int rise = climb(s);
    check(dtBuildTileCacheRegions(&work.alloc, field, rise), "regions");
    require(field.regCount < 0xf8, "tile has too many regions");
    check(dtBuildTileCacheContours(&work.alloc, field, rise, .7f, *work.contours), "contours");
    auto& poly = *work.poly;
    check(dtBuildTileCachePolyMesh(&work.alloc, *work.contours, poly), "polygon mesh");
    if (!poly.npolys)
        return tile;
    require(poly.npolys <= maxPolys && poly.nverts >= 3 && poly.nverts < 65535 && poly.nvp == DT_VERTS_PER_POLYGON,
            "invalid tile polygon count");
    std::fill_n(poly.flags, poly.npolys, 1);
    std::fill_n(poly.areas, poly.npolys, 0);
    dtNavMeshCreateParams params{};
    params.verts = poly.verts;
    params.vertCount = poly.nverts;
    params.polys = poly.polys;
    params.polyAreas = poly.areas;
    params.polyFlags = poly.flags;
    params.polyCount = poly.npolys;
    params.nvp = poly.nvp;
    params.tileX = layer.x;
    params.tileY = layer.z;
    params.tileLayer = layer.level;
    params.userId = id;
    const Vec3 lo = data.lower(layer);
    const Vec3 hi = lo + Vec3(side * s.cell, (top + 1) * s.cellHeight, side * s.cell);
    for (int i = 0; i < 3; ++i) {
        params.bmin[i] = lo[i];
        params.bmax[i] = hi[i];
    }
    params.walkableHeight = s.height;
    params.walkableRadius = s.radius;
    params.walkableClimb = rise * s.cellHeight;
    params.cs = s.cell;
    params.ch = s.cellHeight;
    unsigned char* bytes = nullptr;
    require(dtCreateNavMeshData(&params, &bytes, &tile.count), "Detour tile conversion");
    tile.bytes.reset(bytes);
    return tile;
}
void attach(dtNavMesh& mesh, Tile& tile) {
    if (!tile.bytes)
        return;
    check(mesh.addTile(tile.bytes.get(), tile.count, 0, 0, &tile.ref), "attach tile");
}
void detach(dtNavMesh& mesh, Tile& tile) {
    if (tile.ref)
        check(mesh.removeTile(tile.ref, nullptr, nullptr), "remove tile");
    tile.ref = 0;
}
} // namespace

Navigation3D::Impl::Impl(Data input, uint64_t revision) : data(std::move(input)), version(revision), links(data.links) {
    dtNavMeshParams params{};
    for (int i = 0; i < 3; ++i)
        params.orig[i] = data.origin[i];
    params.tileWidth = params.tileHeight = side * data.settings.cell;
    params.maxTiles = int(data.layers.size());
    params.maxPolys = maxPolys;
    check(mesh.init(&params), "mesh allocation");
    check(query.init(&mesh, 4096), "query allocation");
    require(avoidance.init(24, 40), "avoidance allocation");
    int bytes = 0;
    tiles.reserve(data.layers.size());
    for (int i = 0; i < int(data.layers.size()); ++i) {
        auto& tile = tiles.emplace_back(buildTile(data, i, {}));
        bytes += tile.count;
        require(bytes <= meshBudget, "navigation mesh budget exceeded");
        attach(mesh, tile);
    }
    require(bytes > 0, "no traversable polygons");
    for (auto& link : links) {
        const auto from = project(link.from), to = project(link.to);
        require(from.ref && to.ref && glm::distance(from.position, to.position) > .001f,
                "link needs two distinct points on walkable ground");
        // Resolve authored spots against the unobstructed map once. A future
        // blocker over the landing must close it instead of silently moving it.
        link.from = from.position;
        link.to = to.position;
    }
}

void Navigation3D::Impl::replace(Blocks next, const Block* previous, const Block* requested) {
    // Build every changed patch before touching live tiles. Obstacles that
    // move within one raster footprint do not invalidate active routes.
    std::vector<std::pair<size_t, Tile>> patches;
    int total = 0;
    for (size_t i = 0; i < tiles.size(); ++i) {
        total += tiles[i].count;
        const auto& source = data.layers[i];
        if ((!previous || !touches(data, source, *previous)) && (!requested || !touches(data, source, *requested)))
            continue;
        const auto occupied = obstacleMask(data, source, next);
        if (occupied == tiles[i].blocked)
            continue;
        auto& patch = patches.emplace_back(i, buildTile(data, int(i), occupied));
        total += patch.second.count - tiles[i].count;
        require(total <= meshBudget, "navigation mesh budget exceeded");
    }
    require(total <= meshBudget, "navigation mesh budget exceeded");
    size_t changed = 0;
    try {
        for (auto& [i, tile] : patches) {
            detach(mesh, tiles[i]);
            ++changed;
            attach(mesh, tile);
        }
    } catch (...) {
        while (changed > 0) {
            auto& [i, tile] = patches[--changed];
            detach(mesh, tile);
            attach(mesh, tiles[i]);
        }
        throw;
    }
    for (auto& [i, tile] : patches)
        tiles[i] = std::move(tile);
    blockers = std::move(next);
    if (!patches.empty())
        ++version;
}

Navigation3D::Navigation3D() = default;
Navigation3D::~Navigation3D() = default;
Navigation3D::Navigation3D(Navigation3D&&) noexcept = default;
Navigation3D& Navigation3D::operator=(Navigation3D&&) noexcept = default;
const Navigation3D::Impl& Navigation3D::map() const {
    require(bool(impl_), "bake or load a map first");
    return *impl_;
}
void Navigation3D::bake(const World& world, const NavSettings3D& s, std::span<const NavLink3D> links,
                        NavTriangles3D extra) {
    impl_ = std::make_unique<Impl>(navigation::bake(world, s, links, extra), revision() + 1);
}
void Navigation3D::load(const Json& doc) {
    impl_ = std::make_unique<Impl>(decode(doc), revision() + 1);
}
Json Navigation3D::save() const {
    return encode(map().data);
}
uint64_t Navigation3D::revision() const {
    return impl_ ? impl_->version : 0;
}
const NavSettings3D& Navigation3D::settings() const {
    return map().data.settings;
}
void Navigation3D::block(const std::string& id, Vec3 center, Vec3 size, float yaw) {
    name(id);
    coordinate(center);
    coordinate(size);
    require(size.x > 0 && size.y > 0 && size.z > 0 && std::abs(yaw) <= 1.e6f, "invalid obstacle");
    const auto& active = map().blockers;
    const Block shape{center, size, yaw};
    const auto it = active.find(id);
    if (it != active.end() && it->second == shape)
        return;
    require(it != active.end() || active.size() < maxObstacles, "too many blockers");
    auto next = active;
    next[id] = shape;
    impl_->replace(std::move(next), it == active.end() ? nullptr : &it->second, &shape);
}
bool Navigation3D::unblock(const std::string& id) {
    const auto& active = map().blockers;
    const auto it = active.find(id);
    if (it == active.end())
        return false;
    auto next = active;
    next.erase(id);
    impl_->replace(std::move(next), &it->second, nullptr);
    return true;
}
void Navigation3D::enable(const std::string& id, bool enabled) {
    map();
    for (auto& link : impl_->links)
        if (link.id == id) {
            if (link.enabled != enabled) {
                link.enabled = enabled;
                ++impl_->version;
            }
            return;
        }
    throw std::invalid_argument("navigation: unknown link " + id);
}
Json Navigation3D::inspect(int first, int limit) const {
    const auto& m = map();
    require(first >= 0 && limit >= 0 && limit <= maxPolys, "invalid polygon page");
    int count = 0, bytes = 0;
    Json obstacles = Json::array(), polygons = Json::array();
    for (const auto& [id, b] : m.blockers)
        obstacles.push_back({{"id", id}, {"center", vector(b.center)}, {"size", vector(b.size)}, {"yaw", b.yaw}});
    for (const auto& t : m.tiles) {
        if (!t.ref)
            continue;
        const auto* tile = m.mesh.getTileByRef(t.ref);
        bytes += t.count;
        const int start = std::max(0, first - count);
        count += tile->header->polyCount;
        for (int i = start; i < tile->header->polyCount && int(polygons.size()) < limit; ++i) {
            const auto& p = tile->polys[i];
            Json points = Json::array();
            for (int j = 0; j < p.vertCount; ++j) {
                const float* v = &tile->verts[p.verts[j] * 3];
                points.push_back({v[0], v[1], v[2]});
            }
            polygons.push_back({{"tile", tile->header->userId}, {"vertices", std::move(points)}});
        }
    }
    return {{"revision", m.version},
            {"tiles", m.tiles.size()},
            {"meshBytes", bytes},
            {"polygonCount", count},
            {"first", first},
            {"links", linksJson(m.links)},
            {"blockers", std::move(obstacles)},
            {"polygons", std::move(polygons)}};
}
} // namespace ifscape
