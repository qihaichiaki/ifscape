#include "plane.hpp"
#include "space.hpp"
#include <algorithm>

namespace ifscape {
Physics::Physics() = default;
Physics::~Physics() = default;
void Physics::sync(World& world) {
    // Resolve all file references before removing bodies from a live world.
    const auto [flat, spatial] = world.validatePhysics(true);
    if (flat && !plane_)
        plane_ = std::make_unique<Plane>();
    if (spatial && !space_) {
        jolt::initialize();
        space_ = std::make_unique<Space>();
    }
    if (plane_)
        plane_->sync(world);
    if (space_)
        space_->sync(world);
}
void Physics::step(World& world, std::vector<Contact>& contacts) {
    sync(world);
    contacts.clear();
    if (plane_)
        plane_->simulate(world, contacts);
    if (space_)
        space_->simulate(world, contacts);
    for (auto& c : contacts)
        if (c.b < c.a) {
            c.a.swap(c.b);
            c.normal = -c.normal;
        }
    const auto order = [](const auto& a, const auto& b) {
        return std::tie(a.a, a.b, a.spatial) < std::tie(b.a, b.b, b.spatial);
    };
    if (!space_) {
        std::sort(contacts.begin(), contacts.end(), order);
        return;
    }
    // A pair can produce multiple manifolds, even in one substep.
    // Report even a short-lived impact. Keep one coherent sample per 3D
    // pair, including its point, normal and pre-solve surface velocities.
    std::stable_sort(contacts.begin(), contacts.end(), order);
    size_t written = 0;
    for (auto& hit : contacts) {
        if (written && hit.spatial && !order(contacts[written - 1], hit)) {
            auto& best = contacts[written - 1];
            const bool began = best.began || hit.began;
            if (std::tie(hit.closingSpeed, hit.depth) > std::tie(best.closingSpeed, best.depth))
                best = std::move(hit);
            best.began = began;
        } else {
            if (&contacts[written] != &hit)
                contacts[written] = std::move(hit);
            ++written;
        }
    }
    contacts.resize(written);
}
std::optional<Hit> Physics::raycast(Vec3 origin, Vec3 direction, float distance, const std::string& ignore,
                                    uint16_t mask) const {
    return space_ ? space_->raycast(origin, direction, distance, ignore, mask) : std::nullopt;
}
size_t Physics::count() const {
    return (space_ ? space_->items.size() : 0) + (plane_ ? plane_->items.size() : 0);
}
void Physics::describeMeshes(const World& world, Json& resources) const {
    if (world.collisionMeshes_.empty())
        return;
    auto& info = resources["collision"];
    std::map<const CollisionMesh3D*, size_t> uses;
    size_t instances = 0;
    if (space_)
        for (const auto& [key, surface] : space_->surfaces) {
            instances += surface.uses;
            uses[surface.geometry->source.get()] += surface.uses;
        }
    info = {{"instances", instances},
            {"shapes", space_ ? space_->surfaces.size() : 0},
            {"trees", space_ ? space_->geometry.size() : 0}};
    for (const auto& [file, variants] : world.collisionMeshes_) {
        for (const auto& [rules, mesh] : variants) {
            auto& item = rules.empty() ? info["models"][file] : info["models"][file]["variants"].emplace_back();
            item = {{"vertices", mesh->vertices.size()},
                    {"triangles", mesh->faces.size()},
                    {"discarded", mesh->discarded},
                    {"instances", uses[mesh.get()]}};
            if (!rules.empty())
                item["nodes"] = rules;
            auto& materials = item["materials"] = Json::array();
            for (const auto& material : mesh->materials) {
                if (materials.size() == 64) {
                    item["truncated"] = true;
                    break;
                }
                if (!material.empty())
                    materials.push_back(material);
            }
        }
    }
}
} // namespace ifscape
