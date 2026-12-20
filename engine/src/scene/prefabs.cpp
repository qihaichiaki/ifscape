#include "prefabs.hpp"
#include <stdexcept>

namespace ifscape::scene {
bool assetPath(std::string_view path) {
    if (!path.starts_with("assets/") || path.size() > 240 || path.find_first_of(":\\") != path.npos ||
        path.find('\0') != path.npos)
        return false;
    for (;;) {
        const auto part = path.substr(0, path.find('/'));
        if (part.empty() || part[0] == '.' || part.back() == '.' || part.back() == ' ' || part == "__pycache__")
            return false;
        if (part.size() == path.size())
            return true;
        path.remove_prefix(part.size() + 1);
    }
}
namespace {
constexpr size_t maxNodes = 4096;
constexpr int maxDepth = 32;
void require(bool ok, const std::string& message) {
    if (!ok)
        throw std::invalid_argument(message);
}

bool localName(const std::string& key) {
    return !key.empty() && key != "." && key != ".." && key.find_first_of("/\\") == key.npos &&
           key.find('\0') == key.npos;
}

// Resolve a source only when loading the scene. Store a self-contained
// template so runtime spawns never go back to the filesystem.
struct Resolver {
    const World::DocumentLoader& read;
    std::map<std::string, Json> files;
    std::set<std::string> active;
    size_t visited{};
    Json node(Json base, const Json& changes, bool child, int depth, bool defining) {
        require(depth <= maxDepth && ++visited <= maxNodes, "prefab exceeds 32 levels or 4096 nodes");
        require(changes.is_object(), "expected a prefab object");
        require(!changes.contains("prefab"), "nested prefab references must use source");
        if (changes.contains("source")) {
            require(defining, "an instance cannot load a prefab source");
            const auto path = changes.at("source").get<std::string>();
            require(assetPath(path) && path.ends_with(".prefab.json"), "expected assets/*.prefab.json");
            require(bool(read), "missing prefab loader for " + path);
            require(active.insert(path).second, "cyclic prefab source " + path);
            try {
                auto it = files.find(path);
                if (it == files.end())
                    it = files.emplace(path, read(path)).first;
                base = node(Json::object(), it->second, child, depth + 1, true);
            } catch (const std::exception& e) {
                throw std::invalid_argument(path + ": " + e.what());
            }
            active.erase(path);
        }
        for (const auto& [k, v] : changes.items()) {
            if (k == "source" || k == "children")
                continue;
            if (v.is_null())
                base.erase(k);
            else
                base[k].merge_patch(v);
        }
        if (child)
            require(!base.contains("id") && !base.contains("parent") && !base.contains("body2d") &&
                        !base.contains("body3d"),
                    "child id and parent are automatic; bodies belong to the root");
        if (!changes.contains("children"))
            return base;
        const auto& children = changes.at("children");
        if (children.is_null()) {
            base.erase("children");
            return base;
        }
        require(children.is_object(), "children must be a named object");
        if (!base.contains("children"))
            base["children"] = Json::object();
        auto& result = base.at("children");
        for (const auto& [name, patch] : children.items()) {
            require(localName(name), "invalid prefab child name '" + name + "'");
            const bool found = result.contains(name);
            require(found || (defining && !patch.is_null()), "unknown prefab child '" + name + "'");
            if (patch.is_null()) {
                result.erase(name);
                continue;
            }
            auto prior = found ? std::move(result[name]) : Json::object();
            try {
                result[name] = node(std::move(prior), patch, true, depth + 1, defining);
            } catch (const std::exception& e) {
                throw std::invalid_argument("child '" + name + "': " + e.what());
            }
        }
        if (result.empty())
            base.erase("children");
        return base;
    }
};

void flatten(std::vector<Json>& rows, Json row, const std::string& id, int depth) {
    require(depth <= maxDepth && rows.size() < maxNodes, "prefab exceeds 32 levels or 4096 nodes");
    require(row.is_object() && !row.contains("source") && !row.contains("prefab"), "unresolved prefab");
    row["id"] = id;
    Json children;
    if (row.contains("children")) {
        children = std::move(row["children"]);
        row.erase("children");
        require(children.is_object(), "children must be a named object");
    }
    rows.push_back(std::move(row));
    for (auto& [name, child] : children.items()) {
        require(localName(name) && child.is_object() && !child.contains("id") && !child.contains("parent") &&
                    !child.contains("body2d") && !child.contains("body3d"),
                "invalid prefab child '" + name + "'");
        child["parent"] = id;
        flatten(rows, std::move(child), id + "/" + name, depth + 1);
    }
}
} // namespace

void resolvePrefabs(Json& library, const World::DocumentLoader& read) {
    require(library.is_object(), "prefabs must be an object");
    Resolver resolver{read};
    for (auto& [name, row] : library.items()) {
        resolver.visited = 0;
        try {
            require(!name.empty(), "expected a nonempty prefab name");
            row = resolver.node(Json::object(), row, false, 0, true);
        } catch (const std::exception& e) {
            throw std::invalid_argument("prefab '" + name + "': " + e.what());
        }
    }
}
std::vector<Json> instantiate(const Json& library, const std::string& key, const std::string& id, const Json& changes) {
    require(!id.empty(), "entity id cannot be empty");
    require(library.contains(key), "unknown prefab '" + key + "'");
    require(!changes.contains("id"), "cannot override the instance id");
    Resolver resolver{World::DocumentLoader{}};
    auto row = resolver.node(library.at(key), changes, false, 0, false);
    std::vector<Json> result;
    flatten(result, std::move(row), id, 0);
    return result;
}
} // namespace ifscape::scene
