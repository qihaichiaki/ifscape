#include "internal.hpp"
#include "core/hash.hpp"
#include <set>

namespace ifscape::navigation {
void keys(const Json& j, std::initializer_list<std::string_view> names) {
    require(j.is_object() && j.size() <= names.size(), "expected a navigation object");
    for (const auto& [key, value] : j.items())
        require(std::find(names.begin(), names.end(), key) != names.end(), "unknown field");
}
int index(const Json& j, int max) {
    require(j.is_number_integer() && j.get<double>() >= 0 && j.get<double>() <= max, "integer out of range");
    return j.get<int>();
}
float number(const Json& j) {
    require(j.is_number() && std::isfinite(j.get<float>()), "non-finite number");
    return j.get<float>();
}
float number(const Json& obj, const char* field, float fallback) {
    return obj.contains(field) ? number(obj.at(field)) : fallback;
}
Vec3 point(const Json& j) {
    require(j.is_array() && j.size() == 3, "expected a 3D position");
    return {number(j[0]), number(j[1]), number(j[2])};
}
namespace {
const std::string& text(const Json& j, size_t limit) {
    require(j.is_string() && j.get_ref<const std::string&>().size() <= limit, "string out of range");
    return j.get_ref<const std::string&>();
}
// One tuple per run: length - 1, quantized floor height (ff = void),
// connections. A bounded hex string travels through Lua and plain JSON.
std::string pack(const Layer& tile) {
    std::string out;
    constexpr const char* hex = "0123456789abcdef";
    const auto append = [&](int byte) {
        out.push_back(hex[byte >> 4]);
        out.push_back(hex[byte & 15]);
    };
    for (int i = 0; i < cells;) {
        const int begin = i++;
        while (i < cells && i - begin < 256 && tile.heights[i] == tile.heights[begin] &&
               tile.connections[i] == tile.connections[begin])
            ++i;
        append(i - begin - 1);
        append(tile.heights[begin]);
        append(tile.connections[begin]);
    }
    return out;
}
void unpack(Layer& tile, const std::string& runs) {
    require(runs.size() % 6 == 0, "truncated layer run");
    auto nibble = [](char c) {
        if (c >= '0' && c <= '9')
            return c - '0';
        require(c >= 'a' && c <= 'f', "invalid layer digit");
        return c - 'a' + 10;
    };
    const auto byte = [&](size_t i) { return (nibble(runs[i]) << 4) | nibble(runs[i + 1]); };
    int pos = 0;
    for (size_t i = 0; i < runs.size(); i += 6) {
        const int length = byte(i) + 1;
        require(length <= cells - pos, "layer run overflow");
        std::fill_n(tile.heights.begin() + pos, length, byte(i + 2));
        std::fill_n(tile.connections.begin() + pos, length, byte(i + 4));
        pos += length;
    }
    require(pos == cells, "layer run underflow");
}

Json settingsJson(const NavSettings3D& s) {
    return {{"radius", s.radius}, {"height", s.height}, {"stepHeight", s.stepHeight}, {"slope", s.slope},
            {"mask", s.mask},     {"cell", s.cell},     {"cellHeight", s.cellHeight}};
}
} // namespace

void validate(const NavSettings3D& s) {
    require(s.radius >= .02f && s.radius <= 10 && s.height >= 2 * s.radius && s.height <= 40,
            "invalid agent radius or height");
    require(s.stepHeight >= 0 && s.stepHeight <= s.height * .5f && s.slope >= 0 && s.slope < 90,
            "invalid climb or slope");
    require(s.cell >= .02f && s.cell <= 4 && s.radius <= s.cell * 32 && s.cellHeight >= .005f && s.cellHeight <= 1 &&
                s.height <= 254 * s.cellHeight && s.height >= 3 * s.cellHeight,
            "invalid voxel size for this agent");
}
namespace {
// A tile border is rasterized twice. At an exact climb/clearance threshold,
// one side may lose a cell. Drop a one-sided portal during the original bake
// and reject such records in a saved file. Never infer a cross-floor edge.
void portals(Data& data, bool fresh) {
    using Column = std::vector<const Layer*>;
    std::map<std::pair<int, int>, Column> columns;
    for (const auto& t : data.layers)
        columns[{t.x, t.z}].push_back(&t);
    const int rise = 2 * climb(data.settings) + 1;
    for (auto& t : data.layers) {
        const auto column = [&](int x, int z) -> const Column* {
            auto it = columns.find({x, z});
            return it == columns.end() ? nullptr : &it->second;
        };
        const Column* here = column(t.x, t.z);
        const Column* adjacent[4];
        for (int d = 0; d < 4; ++d)
            adjacent[d] = column(t.x + dx[d], t.z + dz[d]);
        for (int i = 0; i < cells; ++i) {
            if (!(t.connections[i] >> 4))
                continue;
            for (int d = 0; d < 4; ++d) {
                const int portal = 16 << d;
                if (!(t.connections[i] & portal))
                    continue;
                const int x = i % side + dx[d], z = i / side + dz[d];
                const auto* options = x < 0 || z < 0 || x >= side || z >= side ? adjacent[d] : here;
                const int j = (x + side) % side + side * ((z + side) % side);
                const bool paired =
                    options && std::any_of(options->begin(), options->end(), [&](const Layer* other) {
                        return other != &t && (other->connections[j] & (16 << ((d + 2) % 4))) &&
                               std::abs(t.base + t.heights[i] - other->base - other->heights[j]) <= rise;
                    });
                if (!paired) {
                    require(fresh, "unpaired portal");
                    t.connections[i] &= static_cast<unsigned char>(~portal);
                }
            }
        }
    }
}
} // namespace
void validate(Data& data, bool fresh) {
    validate(data.settings);
    coordinate(data.origin);
    require(!data.layers.empty() && data.layers.size() <= maxTiles, "no walkable layers or too many tiles");
    require(data.links.size() <= maxLinks, "too many links");
    std::set<std::string> names;
    for (const auto& link : data.links) {
        name(link.id);
        coordinate(link.from);
        coordinate(link.to);
        require(names.insert(link.id).second, "duplicate link");
        require(link.cost >= 0 && link.cost <= 1.e6f && glm::distance(link.from, link.to) > .001f,
                "invalid crossing cost or endpoints");
    }
    int previous = -1, lastLevel = -1;
    const int rise = climb(data.settings);
    for (const auto& t : data.layers) {
        require(t.x >= 0 && t.z >= 0 && t.x < maxTiles && t.z < maxTiles && t.level >= 0 && t.level < maxLayers &&
                    t.base >= 0 && t.base <= maxHeight,
                "invalid tile bounds");
        const int column = t.z * maxTiles + t.x;
        require(column >= previous && t.level == (column == previous ? lastLevel + 1 : 0), "bad layer order");
        previous = column;
        lastLevel = t.level;
        coordinate(data.lower(t));
        bool occupied = false;
        for (int i = 0; i < cells; ++i) {
            const int con = t.connections[i];
            if (t.heights[i] == empty) {
                require(!con, "connection from a void");
                continue;
            }
            occupied = true;
            require(t.base + t.heights[i] <= maxHeight, "floor outside vertical range");
            require(!(con & (con >> 4)), "ambiguous portal");
            for (int dir = 0; dir < 4; ++dir) {
                if (!(con & (1 << dir)))
                    continue;
                const int x = i % side + dx[dir], z = i / side + dz[dir];
                require(x >= 0 && x < side && z >= 0 && z < side, "out-of-bounds floor connection");
                const int neighbor = x + z * side;
                require(t.heights[neighbor] != empty && (t.connections[neighbor] & (1 << ((dir + 2) % 4))),
                        "unpaired floor connection");
                const int allowance = (con >> 4 || t.connections[neighbor] >> 4) ? rise * 2 : rise;
                require(std::abs(t.heights[i] - t.heights[neighbor]) <= allowance, "floor edge exceeds climb");
            }
        }
        require(occupied, "empty layer");
    }
    portals(data, fresh);
}

NavSettings3D readSettings(const Json& obj) {
    keys(obj, {"radius", "height", "stepHeight", "slope", "mask", "cell", "cellHeight"});
    NavSettings3D s;
    s.radius = number(obj, "radius", s.radius);
    s.height = number(obj, "height", s.height);
    s.stepHeight = number(obj, "stepHeight", s.stepHeight);
    s.slope = number(obj, "slope", s.slope);
    s.cell = number(obj, "cell", s.cell);
    s.cellHeight = number(obj, "cellHeight", s.cellHeight);
    if (obj.contains("mask"))
        s.mask = uint16_t(index(obj.at("mask"), 65535));
    validate(s);
    return s;
}
std::vector<NavLink3D> readLinks(const Json& array) {
    require(array.is_array() && array.size() <= maxLinks, "expected bounded link array");
    std::vector<NavLink3D> out;
    for (const auto& obj : array) {
        keys(obj, {"id", "from", "to", "bidirectional", "enabled", "cost"});
        out.push_back({text(obj.at("id"), 128), point(obj.at("from")), point(obj.at("to")),
                       obj.value("bidirectional", true), obj.value("enabled", true), number(obj, "cost", 0)});
    }
    return out;
}
void bakeJson(Navigation3D& map, const World& world, const Json& options, const Json& links, const Json& geometry,
              int base) {
    const auto settings = readSettings(options);
    const auto crossings = readLinks(links);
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
            const int n = index(v, int(vertices.size()) + base - 1);
            require(n >= base, "Lua triangle indices start at one");
            indices.push_back(uint32_t(n - base));
        }
    }
    map.bake(world, settings, crossings, {vertices, indices});
}
Json linksJson(std::span<const NavLink3D> links) {
    Json out = Json::array();
    for (const auto& link : links)
        out.push_back({{"id", link.id},
                       {"from", vector(link.from)},
                       {"to", vector(link.to)},
                       {"bidirectional", link.bidirectional},
                       {"enabled", link.enabled},
                       {"cost", link.cost}});
    return out;
}
Json encode(const Data& data) {
    Json layers = Json::array();
    for (const auto& t : data.layers) {
        layers.push_back({{"x", t.x}, {"z", t.z}, {"level", t.level}, {"base", t.base}, {"runs", pack(t)}});
    }
    Json doc = {{"format", "ifscape.nav3d"},
                {"version", 1},
                {"tileCells", side},
                {"origin", vector(data.origin)},
                {"settings", settingsJson(data.settings)},
                {"links", linksJson(data.links)},
                {"layers", std::move(layers)}};
    doc["checksum"] = sha256(doc.dump());
    return doc;
}
Data decode(const Json& doc) {
    keys(doc, {"format", "version", "tileCells", "origin", "settings", "links", "layers", "checksum"});
    require(text(doc.at("format"), 24) == "ifscape.nav3d" && index(doc.at("version"), 1) == 1 &&
                index(doc.at("tileCells"), side) == side,
            "unsupported layer format");
    const auto& hash = text(doc.at("checksum"), 64);
    require(hash.size() == 64, "invalid checksum");
    Data data;
    data.origin = point(doc.at("origin"));
    require(doc.at("settings").size() == 7, "incomplete baked settings");
    data.settings = readSettings(doc.at("settings"));
    data.links = readLinks(doc.at("links"));
    for (const auto& link : doc.at("links"))
        require(link.size() == 6, "incomplete baked link");
    const auto& layers = doc.at("layers");
    require(layers.is_array() && !layers.empty() && layers.size() <= maxTiles, "invalid tile count");
    data.layers.reserve(layers.size());
    for (const auto& obj : layers) {
        keys(obj, {"x", "z", "level", "base", "runs"});
        auto& t = data.layers.emplace_back();
        t.x = index(obj.at("x"), maxTiles - 1);
        t.z = index(obj.at("z"), maxTiles - 1);
        t.level = index(obj.at("level"), maxLayers - 1);
        t.base = index(obj.at("base"), maxHeight);
        unpack(t, text(obj.at("runs"), 6 * cells));
    }
    validate(data, false);
    // Derive the digest from bounded canonical data. Never trust native
    // pointers, offsets, polygon references or allocation sizes from disk.
    require(encode(data).at("checksum") == hash, "layer checksum mismatch");
    return data;
}
} // namespace ifscape::navigation

namespace ifscape {
void Navigation3D::loadBytes(std::span<const uint8_t> json) {
    using namespace navigation;
    require(!json.empty() && json.size() <= maxBytes, "invalid map file length");
    std::array<std::set<std::string>, 9> fields;
    int events = 0;
    const auto bounded = [&](int depth, Json::parse_event_t event, Json& value) {
        using Event = Json::parse_event_t;
        require(depth >= 0 && depth < 8 && ++events <= 32768, "JSON depth or event budget exceeded");
        if (event == Event::object_start)
            fields[depth + 1].clear();
        if (event == Event::key) {
            auto& keys = fields[depth];
            require(keys.size() < 16 && keys.insert(text(value, 32)).second, "invalid or duplicate object key");
        }
        if (event == Event::value && value.is_string())
            text(value, 6 * cells);
        return true;
    };
    load(Json::parse(json.begin(), json.end(), bounded));
}
} // namespace ifscape
