#include "surface.hpp"
#include "hull_source.hpp"
#include "physics/particle_contacts.hpp"
#include <glm/gtc/type_ptr.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::cloth {
namespace {
Vec3 normalized(Vec3 value, Vec3 fallback) {
    const float q = glm::dot(value, value);
    return q > 1.e-18f ? value / std::sqrt(q) : fallback;
}
} // namespace
Instance::Instance(Assets& assets, const Entity& entity)
    : owner(entity.instance), model(entity.mesh->model), input(entity.mesh->cloth) {
    input->validate();
    const auto read = [&](const std::string& file, bool simulation, bool renderable) {
        animation::Rig rig;
        std::map<std::array<float, 3>, uint32_t> weld;
        std::vector<Vec3> visual;
        auto& positions = simulation ? solver.rest : visual;
        size_t rows = 0;
        render::decodeModel(
            assets, file, rig,
            [&](render::MeshPart&& part, render::MaterialSource&&, std::span<const render::MeshVertex> vertices,
                std::span<const uint32_t> indices, std::span<const uint8_t>) {
                if (part.skin >= 0 || part.morph || part.terrainTarget)
                    throw std::invalid_argument("cloth requires a static surface without skin, morphs or terrain");
                rows += vertices.size();
                if ((simulation && solver.faces.size() + indices.size() / 3 > 32768) || rows > 524288)
                    throw std::invalid_argument("cloth triangle or vertex limit exceeded");
                Surface scratch;
                auto& section = renderable ? parts.emplace_back() : scratch;
                section.node = rig.bindPose.matrices.at(part.node);
                if (std::abs(glm::determinant(glm::mat3(section.node))) < 1.e-12f)
                    throw std::invalid_argument("singular cloth node");
                const auto normal = glm::transpose(glm::inverse(glm::mat3(section.node)));
                if (renderable) {
                    section.index.assign(indices.begin(), indices.end());
                    section.data.resize(vertices.size() * 10);
                }
                section.point.reserve(vertices.size());
                for (const auto& v : vertices) {
                    const auto p = Vec3(section.node * Vec4(v.position, 1));
                    if (!std::isfinite(glm::dot(p, p)))
                        throw std::invalid_argument("non-finite cloth vertex");
                    const auto [it, first] = weld.emplace(std::array{p.x, p.y, p.z}, uint32_t(weld.size()));
                    if (first)
                        positions.push_back(p);
                    if (renderable) {
                        section.data[10 * section.point.size() + 9] = v.tangent.w;
                        section.tangents |= v.tangent.w != 0;
                        section.uv.push_back(v.uv);
                        if (!simulation)
                            section.bindNormals.push_back(normal * v.normal);
                    }
                    section.point.push_back(it->second);
                }
                if (simulation)
                    for (size_t i = 0; i < indices.size(); i += 3)
                        solver.faces.push_back(
                            {section.point[indices[i]], section.point[indices[i + 1]], section.point[indices[i + 2]]});
            });
        if (!simulation)
            proxy.bind(solver, visual);
    };
    if (!input->proxy.empty())
        read(input->proxy, true, false);
    read(model, input->proxy.empty(), true);
}
// Keeping original render indexing lets the deformation use the same UVs,
// material partitions, motion history and tracing paths as authored morphs.
void Surface::deform(const Solver& solver, const Proxy& proxy) {
    const bool bound = !bindNormals.empty();
    const auto root = bound ? glm::mat3(1) : solver.frame().basis;
    const auto basis = root * glm::mat3(node);
    const auto inverse = glm::inverse(basis);
    const auto normal = glm::transpose(basis) * (!bound && glm::determinant(basis) < 0 ? -1.f : 1.f);
    const auto offset = root * Vec3(node[3]);
    Vec3 lo(1.e30f), hi(-1.e30f);
    for (size_t i = 0; i < point.size(); ++i) {
        const auto id = point[i];
        const Vec3 at = bound ? proxy.posed[id].at : solver.points[id].at;
        const Vec3 up = bound ? proxy.posed[id].rotation * bindNormals[i] : solver.points[id].normal;
        const Vec3 v = inverse * (at - offset);
        const Vec3 n = normalized(normal * up, Vec3(0, 1, 0));
        lo = glm::min(lo, v);
        hi = glm::max(hi, v);
        auto* row = data.data() + 10 * i;
        std::copy_n(glm::value_ptr(v), 3, row);
        std::copy_n(glm::value_ptr(n), 3, row + 3);
        std::fill_n(row + 6, 3, 0.f);
    }
    box = {(hi + lo) * .5f, (hi - lo) * .5f};
    if (!tangents)
        return;
    for (size_t i = 0; i < index.size(); i += 3) {
        const auto a = index[i], b = index[i + 1], c = index[i + 2];
        const Vec2 u = uv[b] - uv[a], v = uv[c] - uv[a];
        const float det = u.x * v.y - u.y * v.x;
        if (std::abs(det) < 1.e-10f)
            continue;
        const auto at = [&](uint32_t j) { return glm::make_vec3(data.data() + 10 * j); };
        const Vec3 t = ((at(b) - at(a)) * v.y - (at(c) - at(a)) * u.y) / det;
        for (auto j : {a, b, c}) {
            auto* row = data.data() + 10 * j + 6;
            const Vec3 sum = glm::make_vec3(row) + t;
            std::copy_n(glm::value_ptr(sum), 3, row);
        }
    }
    for (size_t i = 0; i < point.size(); ++i) {
        auto* row = data.data() + 10 * i;
        const Vec3 n = glm::make_vec3(row + 3), t = glm::make_vec3(row + 6);
        const Vec3 axis = std::abs(n.y) < .99f ? Vec3(0, 1, 0) : Vec3(1, 0, 0);
        const Vec3 projected = normalized(t - n * glm::dot(n, t), glm::normalize(glm::cross(axis, n)));
        std::copy_n(glm::value_ptr(projected), 3, row + 6);
    }
}
void Instance::step(const Context& c, Assets& assets, const Entity& e, float dt) {
    const Mat4 matrix = c.world.matrix(e.id);
    Anchor target{glm::mat3(matrix), Vec3(matrix[3]), {}, {}};
    if (!input->hulls.empty()) {
        const auto& parent = c.world.get(e.parent);
        if (!parent.mesh || parent.mesh->model.starts_with("@") || parent.mesh->cloth ||
            !parent.mesh->instances.empty())
            throw std::invalid_argument("cloth hulls require a glTF parent");
        if (!hulls || !hulls->matches(*parent.mesh))
            hulls = std::make_shared<HullSource>(assets, *parent.mesh, *input);
        hulls->fit(c, e.parent, target.origin, target.hulls);
    }
    target.obstacles.reserve(input->capsules.size());
    const auto endpoint = [&](Vec3 p, const std::string& node) {
        if (node.empty())
            return target.basis * p;
        const Mat4 bone = c.socket(e.parent, node);
        return glm::mat3(bone) * p + (Vec3(bone[3]) - target.origin);
    };
    for (const auto& cap : input->capsules)
        target.obstacles.push_back({endpoint(cap.a, cap.nodeA), endpoint(cap.b, cap.nodeB), cap.radius});
    std::optional<ParticleContacts> world;
    if (input->worldMask)
        world.emplace(c.collision3D(), input->worldMask, e.id, e.parent);
    const Vec3 flow = c.world.environment.windAt({target.origin.x, target.origin.z}, c.worldTime);
    solver.move(*input, std::move(target), flow, float(c.worldTime), dt, world ? &*world : nullptr);
    if (!input->proxy.empty())
        proxy.deform(solver);
    for (auto& part : parts)
        part.deform(solver, proxy);
}
void update(Context& c, Assets& assets, float dt) {
    for (const auto& [id, entity] : c.world.entities()) {
        if (!entity.mesh || (!entity.mesh->cloth && !entity.mesh->deformation))
            continue;
        auto& m = *c.world.get(id).mesh;
        auto& state = m.deformation;
        if (!m.cloth) {
            state.reset();
            continue;
        }
        try {
            if (!state || state->owner != entity.instance || state->model != m.model || state->input != m.cloth)
                state = std::make_shared<Instance>(assets, entity);
            else if (state.use_count() > 1)
                state = std::make_shared<Instance>(*state);
            state->step(c, assets, entity, dt);
        } catch (const std::exception& error) {
            throw std::runtime_error(id + ".mesh.cloth: " + error.what());
        }
    }
}
} // namespace ifscape::cloth
namespace ifscape {
Json Context::cloth3D(const std::string& entity, std::optional<size_t> point) const {
    const auto& e = world.get(entity);
    if (!e.mesh || !e.mesh->cloth)
        throw std::invalid_argument(entity + ": no cloth");
    const auto& state = e.mesh->deformation;
    if (!state || state->owner != e.instance || state->input != e.mesh->cloth || state->model != e.mesh->model)
        return nullptr;
    auto result = state->solver.inspect(point);
    if (!point)
        state->solver.contacts(result, *state->input);
    if (!point && !state->input->proxy.empty()) {
        result["proxy"] = state->input->proxy;
        result["visualPoints"] = state->proxy.posed.size();
        result["maxBindDistance"] = state->proxy.gap;
    }
    return result;
}
} // namespace ifscape
