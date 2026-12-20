#pragma once

#include <ifscape/ifscape.hpp>

namespace ifscape::scene {
bool assetPath(std::string_view path);
void resolvePrefabs(Json& library, const World::DocumentLoader& read);
std::vector<Json> instantiate(const Json& library, const std::string& key, const std::string& id, const Json& changes);
} // namespace ifscape::scene
