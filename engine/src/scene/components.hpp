#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape::scene {
// Use the same component schema in scenes, runtime scripts and observation.
// Patches reject unknown keys and commit only after checking the whole value.
template<class T> Json snapshot(const T& value);
template<class T> void patch(T& value, const Json& fields);
// One document read and one typed base per material for a whole scene,
// cell or observer transaction. No loader is retained by the world.
class MaterialLibrary {
    World::DocumentLoader read_;
    std::map<std::string, Material3D> sources_;

  public:
    explicit MaterialLibrary(World::DocumentLoader read = {}) : read_(std::move(read)) {}
    void apply(Material3D&, const Json&);
    void freeze(Json& prefab);
};
Json worldHeader(const World&);
Json entityRow(const World&, const Entity&, const Vec3* origin = nullptr, const Mat4* node = nullptr);
#if defined(IFSCAPE_DEV) && !defined(__EMSCRIPTEN__)
// In-process identity for a development inspection. Never stored on disk.
void recordRow(const World&, const Entity&, const Vec3& origin, const Mat4* node, std::string& bytes);
#endif
} // namespace ifscape::scene
