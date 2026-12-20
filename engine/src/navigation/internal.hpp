#pragma once
#include <ifscape/navigation3d.hpp>
#include <DetourNavMesh.h>
#include <DetourNavMeshQuery.h>
#include <DetourObstacleAvoidance.h>
#include <DetourAlloc.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <stdexcept>

namespace ifscape::navigation {
constexpr int side = 32, cells = side * side, empty = 255;
constexpr int maxTiles = 2048, maxLayers = 32, maxPolys = 2048, maxLinks = 32, maxCorners = 2048;
constexpr int maxTriangles = 262144, maxHeight = 8191, maxObstacles = 512;
constexpr size_t maxBytes = 16 * 1024 * 1024;
constexpr int dx[] = {-1, 0, 1, 0}, dz[] = {0, 1, 0, -1};
using Grid = std::array<unsigned char, cells>;

inline void require(bool good, std::string_view message) {
    if (!good)
        throw std::invalid_argument("navigation: " + std::string(message));
}
inline void check(dtStatus status, std::string_view operation) {
    if (dtStatusFailed(status))
        throw std::runtime_error("navigation: " + std::string(operation) + " failed (" + std::to_string(status) + ")");
}
inline void coordinate(Vec3 v) {
    for (float f : {v.x, v.y, v.z})
        require(std::abs(f) <= 100000, "invalid world coordinate");
}
inline void steering(Vec3 feet, Vec3 velocity, Vec3 goal, const NavOptions3D& o) {
    coordinate(feet);
    coordinate(velocity);
    coordinate(goal);
    require(o.speed >= .01f && o.speed <= 200 && o.stopDistance >= 0 && o.stopDistance <= 100 &&
                o.repathDistance >= .01f && o.repathDistance <= 100 && o.horizon >= .05f && o.horizon <= 10,
            "invalid steering parameters");
}
inline void name(const std::string& value) {
    require(!value.empty() && value.size() <= 128 && value.find('\0') == std::string::npos, "invalid name");
}
inline Json vector(Vec3 point) {
    return {point.x, point.y, point.z};
}
inline Vec2 flat(Vec3 point) {
    return {point.x, point.z};
}
inline int climb(const NavSettings3D& s) {
    return int(std::floor(s.stepHeight / s.cellHeight + .0001f));
}

struct Layer {
    int x{}, z{}, level{}, base{};
    Grid heights{}, connections{};
};
struct Data {
    NavSettings3D settings;
    Vec3 origin{0};
    std::vector<Layer> layers;
    std::vector<NavLink3D> links;
    Vec3 lower(const Layer& t) const {
        return origin + Vec3(t.x * side * settings.cell, t.base * settings.cellHeight, t.z * side * settings.cell);
    }
};
void validate(const NavSettings3D& settings);
void validate(Data& data, bool fresh);
Data bake(const World&, const NavSettings3D&, std::span<const NavLink3D>, NavTriangles3D);
Data decode(const Json& baked);
Json encode(const Data& data);
Json linksJson(std::span<const NavLink3D> links);
NavSettings3D readSettings(const Json& object);
std::vector<NavLink3D> readLinks(const Json& array);
void bakeJson(Navigation3D&, const World&, const Json& settings, const Json& links, const Json& geometry, int base);
void keys(const Json&, std::initializer_list<std::string_view> names);
float number(const Json&, const char* field, float fallback);
int index(const Json&, int max);
Vec3 point(const Json&);

struct Block {
    Vec3 center, size;
    float yaw;
    bool operator==(const Block&) const = default;
};
using Blocks = std::map<std::string, Block>;
struct Tile {
    std::unique_ptr<unsigned char, decltype(&dtFree)> bytes{nullptr, dtFree};
    int count{};
    dtTileRef ref{};
    Grid blocked{};
};
struct Location {
    Vec3 position{0};
    dtPolyRef ref{};
};
// The navigator owns reusable scratch space. Keep queries off the small Web stack.
struct Scratch {
    std::array<dtPolyRef, maxCorners> corridor, refs;
    std::array<float, maxCorners * 3> corners;
    std::array<float, maxLinks * maxLinks * 4> crossings;
    uint64_t revision{};
};
} // namespace ifscape::navigation

namespace ifscape {
struct Navigation3D::Impl {
    explicit Impl(navigation::Data input, uint64_t revision);
    navigation::Data data;
    uint64_t version{};
    navigation::Blocks blockers;
    std::vector<NavLink3D> links;
    std::vector<navigation::Tile> tiles;
    dtNavMesh mesh;
    dtNavMeshQuery query;
    dtQueryFilter filter;
    mutable navigation::Scratch scratch;
    mutable dtObstacleAvoidanceQuery avoidance;
    void replace(navigation::Blocks next, const navigation::Block* previous, const navigation::Block* requested);
    navigation::Location locate(Vec3 point, float horizontal, float vertical) const;
    navigation::Location project(Vec3 point) const;
    bool visible(Vec3 feet, Vec3 target) const;
    NavPath3D walk(navigation::Location from, navigation::Location to) const;
    NavPath3D search(Vec3 start, Vec3 goal) const;
    Vec2 avoid(const Character3D& actor, Vec2 desired, const NavOptions3D& options,
               std::span<const NavNeighbor3D> neighbors) const;
};
} // namespace ifscape
