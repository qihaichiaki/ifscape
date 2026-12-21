#include "spring.hpp"
#include <ifscape/animation3d.hpp>
#include <algorithm>
#include <cmath>
#include <numbers>
#include <set>
#include <stdexcept>

namespace ifscape {
namespace animation {
namespace {
void fields(const Json& data, std::initializer_list<std::string_view> keys) {
    if (!data.is_object())
        throw std::invalid_argument("spring3D expected an object");
    for (const auto& [key, value] : data.items())
        if (std::find(keys.begin(), keys.end(), key) == keys.end())
            throw std::invalid_argument("unknown spring3D field: " + key);
}
float number(const Json& data, const char* key, float fallback, float min, float max) {
    const auto i = data.find(key);
    if (i == data.end())
        return fallback;
    if (!i->is_number() || !(i->get<float>() >= min && i->get<float>() <= max))
        throw std::invalid_argument(std::string("spring3D out of range: ") + key);
    return i->get<float>();
}
int count(const Json& data, const char* key, int fallback) {
    const auto n = number(data, key, float(fallback), 1, 8);
    if (std::floor(n) != n)
        throw std::invalid_argument(std::string("spring3D expected integer: ") + key);
    return int(n);
}
Vec3 point(const Json& value) {
    if (!value.is_array() || value.size() != 3)
        throw std::invalid_argument("spring3D expected a local [x,y,z]");
    Vec3 p(0);
    for (int i = 0; i < 3; ++i) {
        if (!value[i].is_number() || !(std::abs(value[i].get<float>()) <= 1.e6f))
            throw std::invalid_argument("spring3D expected a finite coordinate within +/-1e6");
        p[i] = value[i].get<float>();
    }
    return p;
}
} // namespace

SpringProfile::SpringProfile(const Rig& rig, const std::string& path, const Json& source) : model(path) {
    fields(source, {"schema", "substeps", "iterations", "teleport", "colliders", "groups", "separations"});
    if (source.at("schema") != "ifscape.spring/1")
        throw std::invalid_argument("spring3D expected schema ifscape.spring/1");
    substeps = count(source, "substeps", 2);
    iterations = count(source, "iterations", 3);
    teleport = number(source, "teleport", 1.8f, .001f, 1.e6f);
    const auto node = [&](const Json& key) { return rig.resolve(key.get_ref<const std::string&>(), path); };

    std::map<std::string, size_t> indices;
    if (const auto it = source.find("colliders"); it != source.end()) {
        if (!it->is_object() || it->size() > 64)
            throw std::invalid_argument("spring3D expected up to 64 named colliders");
        for (const auto& [name, item] : it->items()) {
            fields(item, {"nodeA", "nodeB", "a", "b", "radius", "contactHalfLife"});
            indices.emplace(name, capsules.size());
            auto& c = capsules.emplace_back();
            c.first = node(item.at("nodeA"));
            c.last = item.contains("nodeB") ? node(item.at("nodeB")) : c.first;
            c.a = item.contains("a") ? point(item.at("a")) : Vec3(0);
            c.b = item.contains("b") ? point(item.at("b")) : (item.contains("nodeB") ? Vec3(0) : c.a);
            c.radius = number(item, "radius", 0, 0, 100);
            c.contactHalfLife = number(item, "contactHalfLife", 0, 0, .5f);
            if (name.empty() || c.radius <= 0)
                throw std::invalid_argument("spring3D expected a collider name and positive radius");
        }
    }

    constexpr size_t maxLinks = 2048;
    std::vector<Link> pending;
    std::vector<std::optional<size_t>> drivers(rig.nodes.size());
    const auto& list = source.at("groups");
    if (!list.is_array() || list.empty() || list.size() > 64)
        throw std::invalid_argument("spring3D expected 1..64 groups");
    for (const auto& item : list) {
        fields(item, {"name", "frequency", "damping", "inertia", "velocityHalfLife", "drag", "gravity", "windScale", "radius",
                      "limit", "collide", "stitch", "closed", "chains", "taper", "rootRadius", "bend", "flutter"});
        const auto name = item.value("name", std::string("spring3D"));
        const auto index = groups.size();
        auto& group = groups.emplace_back();
        group.omega = 2.f * std::numbers::pi_v<float> * number(item, "frequency", 3, .1f, 60);
        group.damping = number(item, "damping", .72f, 0, 4);
        group.inertia = number(item, "inertia", .5f, 0, 1);
        group.velocityHalfLife = number(item, "velocityHalfLife", 0, 0, .5f);
        group.drag = number(item, "drag", 1.5f, 0, 50);
        group.gravity = number(item, "gravity", .15f, -4, 4);
        group.wind = number(item, "windScale", 1, 0, 10);
        group.flutter = number(item, "flutter", 0, 0, 3);
        group.bend = number(item, "bend", 0, 0, 1);
        const auto radius = number(item, "radius", 0, 0, 100);
        const auto rootRadius = number(item, "rootRadius", radius, 0, 100);
        const auto angle = glm::radians(number(item, "limit", 30, 0, 175));
        group.limitCos = std::cos(angle);
        group.limitSin = std::sin(angle);
        if (const auto it = item.find("collide"); it != item.end()) {
            if (!it->is_array() || it->size() > capsules.size())
                throw std::invalid_argument(name + ": expected an array of collider names");
            for (const auto& key : *it) {
                const auto found = indices.find(key.get<std::string>());
                auto& colliders = group.colliders;
                if (found == indices.end() ||
                    std::find(colliders.begin(), colliders.end(), found->second) != colliders.end())
                    throw std::invalid_argument(name + ": missing or repeated spring3D collider " + key.dump());
                colliders.push_back(found->second);
            }
        }

        const auto stitch = number(item, "stitch", 0, 0, 1);
        const auto taper = number(item, "taper", 0, 0, 3);
        const bool closed = item.value("closed", false);
        const auto& chains = item.at("chains");
        if (!chains.is_array() || chains.empty() || (stitch && chains.size() < 2) ||
            (closed && (!stitch || chains.size() < 3)))
            throw std::invalid_argument(name + ": expected chains, two or more for stitching, three to close a ring");
        size_t previous = 0;
        const size_t first = pending.size();
        auto sew = [&](size_t a, size_t b, size_t n) {
            for (size_t i = 0; i < n; ++i)
                stitches.push_back({a + i, b + i, stitch});
        };
        for (const auto& chain : chains) {
            if (chain.is_object())
                fields(chain, {"nodes", "tip"});
            const auto& nodes = chain.is_object() ? chain.at("nodes") : chain;
            const bool tip = chain.contains("tip");
            if (!nodes.is_array() || nodes.size() < (tip ? 1u : 2u))
                throw std::invalid_argument(name + ": each chain needs a driver and a terminal node or local tip");
            const size_t start = pending.size(), n = nodes.size() - (tip ? 0 : 1);
            if (n + start > maxLinks)
                throw std::invalid_argument("spring3D exceeds 2048 driven nodes");
            for (size_t i = 0; i < n; ++i) {
                Link link;
                link.node = node(nodes[i]);
                link.group = index;
                link.response = std::pow(float(i + 1) / float(n), taper);
                link.radius = n == 1 ? radius : glm::mix(rootRadius, radius, float(i) / float(n - 1));
                if (drivers[link.node])
                    throw std::invalid_argument(name + ": repeated spring3D driver " + nodes[i].dump());
                drivers[link.node] = pending.size();
                if (i + 1 < nodes.size()) {
                    link.child = node(nodes[i + 1]);
                } else {
                    link.tip = point(chain.at("tip"));
                    if (glm::dot(link.tip, link.tip) < 1.e-12f)
                        throw std::invalid_argument(name + ": zero length tip");
                }
                pending.push_back(link);
            }
            if (stitch && start != first) {
                if (start - previous != n)
                    throw std::invalid_argument(name + ": stitched chains need equal driven lengths");
                sew(previous, start, n);
                if (&chain == &chains.back() && closed)
                    sew(start, first, n);
            }
            previous = start;
        }
    }

    // Solve parent before child, even when a stitched row or an accessory
    // attached to another chain was declared before its parent group.
    std::vector<size_t> sorted(pending.size());
    std::vector<std::optional<size_t>> nearest(rig.nodes.size());
    for (const auto i : rig.hierarchy.order) {
        if (const int parent = rig.nodes[i].parent; parent >= 0)
            nearest[i] = nearest[parent];
        if (const auto d = drivers[i]) {
            auto& link = pending[*d];
            link.parent = nearest[i];
            nearest[i] = sorted[*d] = links.size();
            links.push_back(link);
        }
        if (nearest[i])
            bindings.push_back({i, *nearest[i]});
    }
    if (links.size() != pending.size())
        throw std::invalid_argument(path + ": spring3D missing joint hierarchy");
    // An exported chain can span unweighted helpers, but it cannot skip
    // another driver. Check the nearest driven ancestor in the same pass
    // order used by the solver, independent of profile declaration order.
    for (size_t i = 0; i < links.size(); ++i) {
        if (const auto child = links[i].child) {
            const int parent = rig.nodes[*child].parent;
            if (parent < 0 || nearest[parent] != i)
                throw std::invalid_argument("spring3D expected the nearest driven ancestor of #" +
                                            std::to_string(*child));
        }
    }
    for (auto& s : stitches) {
        s.a = sorted[s.a];
        s.b = sorted[s.b];
    }

    // A sparse set of opposed layer pairs avoids an all-pairs proximity
    // test. Resolve driver identities after sorting, including numeric aliases.
    if (const auto it = source.find("separations"); it != source.end()) {
        if (!it->is_array() || it->size() > links.size() * 4)
            throw std::invalid_argument("spring3D expected up to four separations per driven node on average");
        std::set<std::pair<size_t, size_t>> seen;
        for (const auto& pair : *it) {
            fields(pair, {"a", "b", "fraction"});
            const auto a = drivers.at(node(pair.at("a")));
            const auto b = drivers.at(node(pair.at("b")));
            if (!a || !b || a == b || !seen.emplace(std::min(*a, *b), std::max(*a, *b)).second)
                throw std::invalid_argument("spring3D separations require distinct, unrepeated driver pairs");
            separations.push_back({sorted[*a], sorted[*b], number(pair, "fraction", .5f, 0, 1)});
        }
    }
}
} // namespace animation

Spring3D::Spring3D(const Context& c, const std::string& model, const Json& profile)
    : profile_(std::make_shared<animation::SpringProfile>(AnimationPlayer3D::source(c, model), model, profile)) {}

size_t Spring3D::size() const { return profile_->links.size(); }

SpringReport3D Spring3D::step(Context& c, const std::string& id, const SpringTick3D& tick) const {
    auto& mesh = c.world.get(id).mesh;
    if (!mesh || mesh->model != profile_->model || mesh->cloth || !mesh->instances.empty())
        throw std::invalid_argument(id + ": spring3D needs a matching glTF actor without cloth or instances");
    const auto& rig = AnimationPlayer3D::source(c, mesh->model);
    return animation::advanceSprings(rig, *mesh, c.world.matrix(id), profile_, tick);
}

SpringReport3D Spring3D::inspect(const Mesh& mesh) { return mesh.springs ? mesh.springs->report : SpringReport3D{}; }

void Spring3D::reset(Mesh& mesh) { mesh.springs.reset(); }
} // namespace ifscape
