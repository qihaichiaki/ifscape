#pragma once
#include <ifscape/navigation3d.hpp>

namespace ifscape {
class Assets;
}
namespace ifscape::script3d {
// Keep runtime maps and cached corridors out of the serializable Lua state.
// A fresh script sandbox owns fresh maps and reproduces all gameplay edits.
class Navigation {
  public:
    static constexpr int maxAgents = 256;
    struct Request {
        std::string id;
        Vec3 feet{0}, velocity{0}, goal{0};
        NavOptions3D options;
    };
    uint64_t bake(const std::string& id, const World&, const Json& settings, const Json& links, const Json& geometry);
    uint64_t load(const std::string& id, const Json& data);
    uint64_t loadAsset(const std::string& id, Assets& store, const std::string& path);
    Navigation3D& map(const std::string& id);
    uint64_t block(const std::string& id, const std::string& name, const Json& shape);
    Json nearest(const std::string& id, const Json& location, float horizontal, float vertical);
    Json path(const std::string& id, const Json& from, const Json& to);
    NavStep3D steer(const std::string& id, const std::string& agent, const Character3D& actor, Vec3 goal,
                    const NavOptions3D& options, std::span<const NavNeighbor3D> neighbors);
    std::vector<NavStep3D> steer(const std::string& id, std::span<const Request> requests);
    bool reset(const std::string& id, const std::string& agent);

  private:
    struct Entry {
        Navigation3D map;
        std::map<std::string, NavAgent3D> agents;
    };
    std::map<std::string, Entry> entries_;
    Entry& get(const std::string& id);
    template <class F> uint64_t define(const std::string& id, F fill);
};
} // namespace ifscape::script3d
