#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {
namespace animation {
struct SpringProfile;
}

// Runtime input for secondary motion. Wind is a world-space velocity in m/s.
// Call once after advancing the actor, applying layers and solving foot IK.
struct SpringTick3D {
    Vec3 wind{0};
    float seconds = 1.f / 60;
    bool reset = false;
};

struct SpringReport3D {
    size_t joints{}, contacts{};
    float maxOffset{}; // largest tip displacement from the animated pose, in world metres
    bool reset{};
    float rmsSpeed{};     // RMS speed relative to the animated tips across this tick, m/s
    size_t separations{}; // active ordered layer constraints on the last projection
};

// An immutable profile may drive multiple actors. Each Mesh holds its own
// immutable result until the next step, so requesting a socket, a shadow or
// another view never advances the simulation.
class Spring3D {
  public:
    Spring3D(const Context& c, const std::string& model, const Json& profile);
    size_t size() const;
    SpringReport3D step(Context& c, const std::string& id, const SpringTick3D& tick = {}) const;
    static SpringReport3D inspect(const Mesh& mesh);
    static void reset(Mesh& mesh);

  private:
    std::shared_ptr<const animation::SpringProfile> profile_;
};
} // namespace ifscape
