#include "cloth_fit.hpp"
#include "physics/cloth/surface.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <numeric>

namespace ifscape {
namespace {
using Triangle = std::array<Vec3, 3>;
using D = glm::dvec3;
struct Bounds {
    Vec3 low{1.e30f}, high{-1.e30f};
    void add(Vec3 v) {
        low = glm::min(v, low);
        high = glm::max(v, high);
    }
    void add(const Bounds& b) {
        add(b.low);
        add(b.high);
    }
    void add(const Triangle& f) {
        for (auto v : f)
            add(v);
    }
    bool touches(const Bounds& b) const {
        return glm::all(glm::lessThanEqual(low, b.high)) && glm::all(glm::lessThanEqual(b.low, high));
    }
};

// Intersect both faces with the other plane, then clip along their common
// line. Tangency, collapsed triangles and coplanar patches are not crossings.
// Keep the thin interval in double precision even for a large character.
bool section(const Triangle& t, const D& p, const D& n, D& a, D& b) {
    const auto s = [&](int i) { return glm::dot(D(t[i]) - p, n); };
    const double d[] = {s(0), s(1), s(2)};
    if (std::min({d[0], d[1], d[2]}) >= 0 || std::max({d[0], d[1], d[2]}) <= 0)
        return false;
    const int first = (d[0] > 0) == (d[1] > 0) ? 2 : (d[0] > 0) == (d[2] > 0) ? 1 : 0;
    const auto hit = [&](int other) {
        return D(t[first]) + (D(t[other]) - D(t[first])) * (d[first] / (d[first] - d[other]));
    };
    a = hit((first + 1) % 3);
    b = hit((first + 2) % 3);
    return true;
}
D normal(const Triangle& t) {
    return glm::cross(D(t[1]) - D(t[0]), D(t[2]) - D(t[0]));
}
double crossing(const Triangle& body, const Triangle& sheet, const D& plane, Vec3& at, Vec3& weights) {
    D a, b, c, d;
    if (!section(body, D(sheet[0]), plane, a, b))
        return 0;
    const auto n = normal(body);
    if (!section(sheet, D(body[0]), n, c, d))
        return 0;
    const auto dir = b - a;
    const double r = glm::dot(dir, dir);
    if (r < 1.e-18)
        return 0;
    const auto x = glm::dot(c - a, dir), y = glm::dot(d - a, dir);
    const auto lo = std::max(0., std::min(x, y)), hi = std::min(r, std::max(x, y));
    if (hi <= lo)
        return 0;
    const auto mid = a + dir * ((lo + hi) * .5 / r);
    at = Vec3(mid);
    const auto bary = [&](int i, int j) {
        return glm::dot(glm::cross(D(body[i]) - mid, D(body[j]) - mid), n) / glm::dot(n, n);
    };
    weights = Vec3(bary(1, 2), bary(2, 0), bary(0, 1));
    return (hi - lo) / std::sqrt(r);
}

struct JointHit {
    double length{}, longest{};
    Vec3 at{};
    uint32_t face{};
};
struct Curve {
    uint32_t triangles{}, segments{};
    double length{};
    std::map<size_t, JointHit> hits;
    Json report(const Vec3& origin, const std::vector<std::string>& names) const {
        Json out = {{"triangles", triangles}, {"segments", segments}, {"length", length}};
        if (hits.empty())
            return out;
        std::vector<size_t> order;
        for (auto& [joint, hit] : hits)
            order.push_back(joint);
        std::stable_sort(order.begin(), order.end(),
                         [&](auto a, auto b) { return hits.at(a).length > hits.at(b).length; });
        auto& joints = out["joints"] = Json::array();
        for (size_t i = 0; i < std::min<size_t>(6, order.size()); ++i) {
            const auto& hit = hits.at(order[i]);
            const Vec3 p = origin + hit.at;
            joints.push_back(
                {{"node", names.at(order[i])}, {"length", hit.length}, {"at", {p.x, p.y, p.z}}, {"face", hit.face}});
        }
        return out;
    }
};
struct Vertex {
    Vec3 position;
    Vec4 joints, weights;
};
struct Part {
    int node, skin;
    std::vector<Vertex> input;
    std::vector<uint32_t> index;
    std::unique_ptr<render::MorphGeometry> morph;
};
struct Link {
    Bounds box;
    uint32_t left{}, right{}, begin{}, end{};
};
struct Face {
    Triangle v;
    Bounds box;
    uint32_t part, offset;
};
} // namespace

// The development trace owns its geometry. No GPU readback or retained
// world pointers. A generation change discards even identically named files.
struct ClothFit::Body {
    std::string model;
    uint32_t generation;
    animation::Rig rig;
    animation::Pose pose;
    animation::PoseWorkspace work;
    std::vector<std::string> names;
    std::vector<Part> parts;
    std::vector<uint8_t> mask, selection;
    std::vector<float> morphed;
    std::vector<Vec3> positions;
    std::vector<Face> faces;
    std::vector<uint32_t> order;
    std::vector<Link> links;

    Body(Assets& assets, const std::string& file, uint32_t epoch) : model(file), generation(epoch) {
        size_t vertices = 0, triangles = 0;
        render::decodeModel(assets, file, rig,
                            [&](render::MeshPart&& p, render::MaterialSource&&,
                                std::span<const render::MeshVertex> input, std::span<const uint32_t> index,
                                std::span<const uint8_t>) {
                                vertices += input.size();
                                triangles += index.size() / 3;
                                if (vertices > 2000000 || triangles > 2000000)
                                    throw std::invalid_argument("clothFit parent exceeds 2M vertex or triangle limit");
                                auto& part = parts.emplace_back();
                                part.node = p.node;
                                part.skin = p.skin;
                                part.morph = std::move(p.morph);
                                part.index.assign(index.begin(), index.end());
                                part.input.reserve(input.size());
                                for (const auto& v : input)
                                    part.input.push_back({v.position, v.joints, v.weights});
                            });
        for (size_t i = 0; i < rig.nodes.size(); ++i)
            names.push_back("#" + std::to_string(i));
        for (auto& [name, id] : rig.nodeNames)
            if (!rig.ambiguous.contains(id))
                names.at(id) = name;
    }

    uint32_t split(uint32_t first, uint32_t end) {
        const uint32_t id = uint32_t(links.size());
        links.emplace_back();
        if (end - first <= 6) {
            links[id].begin = first;
            links[id].end = end;
            return id;
        }
        Bounds limits;
        for (auto j = first; j < end; ++j)
            limits.add(faces[order[j]].box);
        auto d = limits.high - limits.low;
        const int axis = d.x > d.y ? (d.x > d.z ? 0 : 2) : (d.y > d.z ? 1 : 2);
        auto key = [&](uint32_t i) {
            auto& b = faces[i].box;
            return b.low[axis] + b.high[axis];
        };
        auto mid = first + (end - first) / 2;
        std::nth_element(order.begin() + first, order.begin() + mid, order.begin() + end,
                         [&](auto a, auto b) { return key(a) < key(b); });
        links[id].left = split(first, mid);
        links[id].right = split(mid, end);
        return id;
    }
    void update(const Mesh& mesh, const Mat4& matrix) {
        rig.select(mesh.nodes, mask, model);
        rig.evaluate(mesh, false, pose, work, animation::PoseOutput::Skin);
        faces.clear();
        for (uint32_t j = 0; j < parts.size(); ++j) {
            auto& p = parts[j];
            if (!mask.empty() && !mask[p.node])
                continue;
            const bool morph = p.morph && p.morph->column[0] >= 0;
            if (morph)
                p.morph->bake(std::span(pose.morphs).subspan(p.morph->first, p.morph->targets.size()), morphed);
            positions.resize(p.input.size());
            for (size_t i = 0; i < p.input.size(); ++i) {
                auto& v = p.input[i];
                Vec4 point(
                    morph ? glm::make_vec3(morphed.data() + i * p.morph->stride + p.morph->column[0]) : v.position, 1);
                Vec4 world(0);
                if (p.skin < 0)
                    world = pose.matrices[p.node] * point;
                else
                    for (int k = 0; k < 4; ++k)
                        if (v.weights[k] > 0)
                            world += v.weights[k] * (pose.palettes[p.skin].at(size_t(v.joints[k])) * point);
                positions[i] = Vec3(matrix * world);
            }
            for (uint32_t i = 0; i < p.index.size(); i += 3) {
                Face f{{positions[p.index[i]], positions[p.index[i + 1]], positions[p.index[i + 2]]}, {}, j, i};
                f.box.add(f.v);
                faces.push_back(f);
            }
        }
        if (order.size() != faces.size() || selection != mask) {
            selection = mask;
            order.resize(faces.size());
            std::iota(order.begin(), order.end(), 0u);
            links.clear();
            if (!faces.empty())
                split(0, uint32_t(faces.size()));
        }
        for (auto it = links.rbegin(); it != links.rend(); ++it) {
            auto& node = *it;
            node.box = Bounds{};
            if (node.left) {
                node.box.add(links[node.left].box);
                node.box.add(links[node.right].box);
            } else
                for (auto j = node.begin; j < node.end; ++j)
                    node.box.add(faces[order[j]].box);
        }
    }
    size_t bone(const Face& f, Vec3 bary) const {
        const auto& p = parts[f.part];
        if (p.skin < 0)
            return p.node;
        std::array<float, animation::maxSkinJoints> votes{};
        size_t key = 0;
        for (int i = 0; i < 3; ++i) {
            const auto& v = p.input[p.index[f.offset + i]];
            for (int j = 0; j < 4; ++j)
                if (v.weights[j] > 0) {
                    auto id = size_t(v.joints[j]);
                    votes.at(id) += v.weights[j] * bary[i];
                    if (votes[id] > votes[key])
                        key = id;
                }
        }
        return rig.skins[p.skin].nodes.at(key);
    }

    void query(const Triangle& tri, Curve& curve) const {
        const auto number = curve.triangles++;
        Bounds box;
        box.add(tri);
        auto plane = normal(tri);
        uint32_t stack[32] = {}, count = 1;
        while (count) {
            const auto& node = links[stack[--count]];
            if (!box.touches(node.box))
                continue;
            if (node.left) {
                stack[count++] = node.left;
                stack[count++] = node.right;
                continue;
            }
            for (auto j = node.begin; j < node.end; ++j) {
                const auto& face = faces[order[j]];
                if (!box.touches(face.box))
                    continue;
                Vec3 at, bary;
                const auto length = crossing(face.v, tri, plane, at, bary);
                if (length < 1.e-8)
                    continue;
                curve.length += length;
                ++curve.segments;
                auto& hit = curve.hits[bone(face, bary)];
                hit.length += length;
                if (length > hit.longest) {
                    hit.longest = length;
                    hit.at = at;
                    hit.face = number;
                }
            }
        }
    }
};

ClothFit::ClothFit(std::string id) : id_(std::move(id)) {
    if (id_.empty() || id_.size() > 1024)
        throw std::invalid_argument("invalid clothFit entity id");
}
ClothFit::~ClothFit() = default;
Json ClothFit::sample(const Context& c, Assets& assets, uint32_t generation) {
    const auto& entities = c.world.entities();
    auto it = entities.find(id_);
    if (it == entities.end())
        return {{"missing", "entity"}};
    const auto& e = it->second;
    if (!e.mesh || !e.mesh->deformation)
        return {{"missing", "cloth"}};
    const auto parent = entities.find(e.parent);
    if (parent == entities.end() || !parent->second.mesh)
        return {{"missing", "parent"}};
    const auto& mesh = *parent->second.mesh;
    if (mesh.model.empty() || mesh.model.starts_with("@") || mesh.cloth || !mesh.instances.empty())
        return {{"missing", "parentModel"}};
    const auto& cloth = *e.mesh->deformation;
    const auto& solver = cloth.solver;
    const auto& frame = solver.frame();
    if (!body_ || body_->model != mesh.model || body_->generation != generation)
        body_ = std::make_unique<Body>(assets, mesh.model, generation);
    auto mat = c.world.matrix(e.parent);
    mat[3] -= Vec4(frame.origin, 0);
    body_->update(mesh, mat);
    if (body_->faces.empty())
        return {{"missing", "faces"}};
    Curve display;
    std::vector<Vec3> points;
    for (const auto& surface : cloth.parts) {
        const Mat4 local = Mat4(frame.basis) * surface.node;
        points.resize(surface.point.size());
        for (size_t i = 0; i < points.size(); ++i)
            points[i] = Vec3(local * Vec4(glm::make_vec3(surface.data.data() + 10 * i), 1));
        const auto& ix = surface.index;
        for (size_t i = 0; i < ix.size(); i += 3)
            body_->query({points[ix[i]], points[ix[i + 1]], points[ix[i + 2]]}, display);
    }
    Json out = {{"parent", e.parent},
                {"bodyTriangles", body_->faces.size()},
                {"display", display.report(frame.origin, body_->names)}};
    if (!cloth.input->proxy.empty()) {
        Curve simulation;
        for (auto& f : solver.faces)
            body_->query({solver.points[f[0]].at, solver.points[f[1]].at, solver.points[f[2]].at}, simulation);
        out["proxy"] = simulation.report(frame.origin, body_->names);
    }
    return out;
}
} // namespace ifscape
