#include "internal.hpp"
#include <Recast.h>
#include <glm/gtc/quaternion.hpp>
#include <numbers>

namespace ifscape::navigation {
namespace {
struct Triangle {
    Vec3 a, b, c;
    unsigned char area;
};
struct Surfaces {
    std::vector<Triangle> triangles;
    Vec3 lo{1.e6f}, hi{-1.e6f};
    float slope;

    explicit Surfaces(float angle) : slope(std::cos(glm::radians(angle))) {}
    void append(Vec3 a, Vec3 b, Vec3 c) {
        require(triangles.size() < maxTriangles, "too many triangles");
        coordinate(a);
        coordinate(b);
        coordinate(c);
        const Vec3 normal = glm::cross(b - a, c - a);
        const float length = glm::length(normal);
        require(length > 1.e-9f, "degenerate triangle");
        const auto area = normal.y / length >= slope - 1.e-6f ? RC_WALKABLE_AREA : RC_NULL_AREA;
        triangles.push_back({a, b, c, area});
        lo = glm::min(lo, glm::min(a, glm::min(b, c)));
        hi = glm::max(hi, glm::max(a, glm::max(b, c)));
    }
    void solid(const World& world, const Entity& e) {
        const auto& shape = *e.body3d;
        const Vec3 center = e.position + shape.displacement(e.rotation);
        const glm::mat3 basis = glm::mat3_cast(glm::quat(glm::radians(e.rotation)));
        if (shape.shape == "mesh") {
            const auto& mesh = *world.collisionMesh(e);
            const bool mirror = (e.scale.x < 0) ^ (e.scale.y < 0) ^ (e.scale.z < 0);
            const auto vertex = [&](uint32_t index) { return center + basis * (e.scale * mesh.vertices[index]); };
            for (const auto& f : mesh.faces)
                append(vertex(f.a), vertex(mirror ? f.c : f.b), vertex(mirror ? f.b : f.c));
            return;
        }
        const Vec3 half = shape.size * .5f;
        require(half.x > 0 && half.y > 0 && half.z > 0, "invalid body dimensions");
        if (shape.shape == "box") {
            for (int i = 0; i < 3; ++i)
                for (float sign : {-1.f, 1.f}) {
                    const int j = (i + 1) % 3, k = (i + 2) % 3;
                    const Vec3 face = center + basis[i] * half[i] * sign;
                    const Vec3 u = basis[j] * half[j], v = basis[k] * half[k] * sign;
                    append(face - u - v, face + u - v, face + u + v);
                    append(face + u + v, face - u + v, face - u - v);
                }
            return;
        }
        require(shape.shape == "sphere" || shape.shape == "capsule", "unknown body shape");
        const float r = half.x, segment = shape.shape == "capsule" ? half.y - r : 0;
        require(segment >= 0, "invalid capsule");
        constexpr int sides = 16, bands = 4;
        // A circumscribed ring keeps a grazing route outside a smooth cylinder.
        auto vertex = [&](int ring, int slice, int sign) {
            const float latitude = ring * (.5f * std::numbers::pi_v<float> / bands);
            const float longitude = (slice % sides) * (2.f * std::numbers::pi_v<float> / sides);
            const float radius =
                ring == bands ? 0 : r * std::cos(latitude) / std::cos(std::numbers::pi_v<float> / sides);
            return center + basis * Vec3(radius * std::cos(longitude), sign * (segment + r * std::sin(latitude)),
                                         radius * std::sin(longitude));
        };
        for (int j = 0; j < sides; ++j) {
            if (segment > 0) {
                const auto a = vertex(0, j, -1), b = vertex(0, j, 1), c = vertex(0, j + 1, 1), d = vertex(0, j + 1, -1);
                append(a, b, c);
                append(c, d, a);
            }
            for (int sign : {-1, 1})
                for (int i = 0; i < bands; ++i) {
                    const auto a = vertex(i, j, sign), b = vertex(i + 1, j, sign);
                    const auto c = vertex(i + 1, j + sign + sides, sign), d = vertex(i, j + sign + sides, sign);
                    append(a, b, d);
                    if (i + 1 < bands)
                        append(b, c, d);
                }
        }
    }
};

// Recast v1.6 reserves one sweep per column. Check the number of new runs
// in stacked rows before handing it the compact heightfield.
void checkRows(const rcCompactHeightfield& field, int border) {
    for (int z = border; z < field.height - border; ++z) {
        int starts = 0;
        for (int x = border; x < field.width - border; ++x) {
            const auto& cell = field.cells[x + z * field.width];
            for (unsigned i = cell.index; i < cell.index + cell.count; ++i) {
                if (field.areas[i] == RC_NULL_AREA)
                    continue;
                const int left = rcGetCon(field.spans[i], 0);
                if (x == border || left == RC_NOT_CONNECTED ||
                    field.areas[field.cells[x - 1 + z * field.width].index + left] == RC_NULL_AREA)
                    ++starts;
            }
        }
        require(starts <= field.width, "too many stacked runs in one tile row");
    }
}

struct Raster {
    Data& out;
    const NavSettings3D& s;
    int clearance, step, radius, border, width;
    rcContext ctx{false};
    std::vector<float> positions;
    std::vector<unsigned char> areas;
    explicit Raster(Data& data)
        : out(data), s(data.settings), clearance(int(std::ceil(s.height / s.cellHeight))), step(climb(s)),
          radius(int(std::ceil(s.radius / s.cell))), border(radius + 3), width(side + 2 * border) {}
    void tile(int x, int z, float top, std::span<const Triangle> faces, std::span<const int> selected) {
        if (selected.empty())
            return;
        positions.clear();
        areas.clear();
        for (int index : selected) {
            const auto& t = faces[index];
            for (Vec3 v : {t.a, t.b, t.c})
                positions.insert(positions.end(), {v.x, v.y, v.z});
            areas.push_back(t.area);
        }
        const float lo[] = {out.origin.x + (x * side - border) * s.cell, out.origin.y + .5f * s.cellHeight,
                            out.origin.z + (z * side - border) * s.cell};
        const float hi[] = {lo[0] + width * s.cell, top, lo[2] + width * s.cell};
        rcHeightfield solid;
        require(rcCreateHeightfield(&ctx, solid, width, width, lo, hi, s.cell, s.cellHeight), "heightfield allocation");
        require(rcRasterizeTriangles(&ctx, positions.data(), areas.data(), int(areas.size()), solid, step),
                "triangle rasterization");
        rcFilterLowHangingWalkableObstacles(&ctx, step, solid);
        rcFilterLedgeSpans(&ctx, clearance, step, solid);
        rcFilterWalkableLowHeightSpans(&ctx, clearance, solid);
        // Compact neighbor indices have only six bits. Reject excessive
        // vertical complexity before packing the linked spans.
        for (int i = 0; i < width * width; ++i) {
            int count = 0;
            for (auto* p = solid.spans[i]; p; p = p->next)
                if (p->area)
                    ++count;
            require(count <= maxLayers, "too many stacked floors");
        }
        if (!rcGetHeightFieldSpanCount(&ctx, solid))
            return;
        rcCompactHeightfield compact;
        require(rcBuildCompactHeightfield(&ctx, clearance, step, solid, compact), "compact heightfield");
        require(rcErodeWalkableArea(&ctx, radius, compact), "clearance erosion");
        checkRows(compact, border);
        rcHeightfieldLayerSet result;
        require(rcBuildHeightfieldLayers(&ctx, compact, border, clearance, result), "floor partition");
        int level = 0;
        for (int i = 0; i < result.nlayers; ++i) {
            const auto& field = result.layers[i];
            require(field.width == side && field.height == side, "unexpected layer size");
            Layer t{x, z, level, field.hmin};
            bool any = false;
            for (int j = 0; j < cells; ++j) {
                const bool occupied = field.areas[j] != RC_NULL_AREA;
                t.heights[j] = occupied ? field.heights[j] : empty;
                t.connections[j] = occupied ? field.cons[j] : 0;
                require(!occupied || t.heights[j] != empty, "floor span exceeds layer precision");
                any |= occupied;
            }
            if (!any)
                continue;
            require(level < maxLayers && out.layers.size() < maxTiles, "layer budget exceeded");
            out.layers.push_back(t);
            ++level;
        }
    }
};
} // namespace

Data bake(const World& world, const NavSettings3D& s, std::span<const NavLink3D> links, NavTriangles3D extra) {
    validate(s);
    require(links.size() <= maxLinks, "too many links");
    require(extra.vertices.size() <= 3 * maxTriangles && extra.indices.size() <= 3 * maxTriangles &&
                extra.indices.size() % 3 == 0,
            "invalid triangle count");
    Surfaces model(s.slope);
    for (const auto& [id, e] : world.entities()) {
        if (e.body3d && !e.body3d->sensor && e.body3d->type == "static" && (e.body3d->category & s.mask))
            model.solid(world, e);
    }
    for (size_t i = 0; i < extra.indices.size(); i += 3) {
        const auto a = extra.indices[i], b = extra.indices[i + 1], c = extra.indices[i + 2];
        require(std::max({a, b, c}) < extra.vertices.size(), "triangle vertex out of range");
        model.append(extra.vertices[a], extra.vertices[b], extra.vertices[c]);
    }
    require(!model.triangles.empty(), "no static geometry");
    Data out;
    out.settings = s;
    out.links.assign(links.begin(), links.end());
    // A half-height bias puts horizontal floors at their authored altitude.
    const auto align = [](float value, float cell) { return std::floor(value / cell) * cell; };
    out.origin = {align(model.lo.x, s.cell), align(model.lo.y, s.cellHeight) - 2 * s.cellHeight,
                  align(model.lo.z, s.cell)};
    const Vec3 span = model.hi - out.origin;
    require(span.y / s.cellHeight < maxHeight - 2, "vertical extent exceeds voxel precision");
    const float size = side * s.cell;
    const int nx = std::max(1, int(std::ceil(span.x / size))), nz = std::max(1, int(std::ceil(span.z / size)));
    require(nx <= maxTiles && nz <= maxTiles && nx * nz <= maxTiles, "map too wide, increase cell size or split it");
    Raster raster(out);
    const float margin = raster.border * s.cell;
    std::vector<std::vector<int>> bins(nx * nz);
    size_t references = 0;
    for (size_t i = 0; i < model.triangles.size(); ++i) {
        const auto& t = model.triangles[i];
        const Vec3 low = (glm::min(t.a, glm::min(t.b, t.c)) - out.origin - margin) / size;
        const Vec3 high = (glm::max(t.a, glm::max(t.b, t.c)) - out.origin + margin) / size;
        for (int z = std::max(0, int(low.z)); z <= std::min(nz - 1, int(high.z)); ++z)
            for (int x = std::max(0, int(low.x)); x <= std::min(nx - 1, int(high.x)); ++x) {
                require(++references <= 8 * maxTriangles, "too many overlapping triangles");
                bins[x + z * nx].push_back(int(i));
            }
    }
    for (int z = 0; z < nz; ++z)
        for (int x = 0; x < nx; ++x)
            raster.tile(x, z, model.hi.y + 2 * s.cellHeight, model.triangles, bins[x + z * nx]);
    validate(out, true);
    return out;
}
} // namespace ifscape::navigation
