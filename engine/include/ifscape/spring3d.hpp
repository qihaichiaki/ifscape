#pragma once
#include <ifscape/ifscape.hpp>
#include <span>

namespace ifscape {
namespace animation {
struct SpringProfile;
}

// Static scenery for this tick. Full extents, world metres, yaw in degrees.
// Cylinders have a vertical axis and equal X and Z diameters.
struct SpringObstacle3D {
    Vec3 center{0}, size{1};
    float yaw = 0;
    bool round = false;
    static SpringObstacle3D cylinder(Vec3 center, float radius, float height) {
        return {center, {2 * radius, height, 2 * radius}, 0, true};
    }
};

// Runtime input for secondary motion. Wind is a world-space velocity in m/s.
// Call once after advancing the actor, applying layers and solving foot IK.
struct SpringTick3D {
    Vec3 wind{0};
    float seconds = 1.f / 60;
    bool reset = false;
    static constexpr size_t maxObstacles = 8;
    std::span<const SpringObstacle3D> obstacles{};
    // Slot 0 is disabled. Save after a step, load without advancing the
    // clock. The caller restores the corresponding animation and root.
    static constexpr unsigned maxSlots = 16;
    unsigned saveSlot{}, loadSlot{};
    // Optional rigidRig parts absent from this step. Bits are profile-defined.
    uint32_t disabledParts{};
};

struct SpringReport3D {
    size_t joints{}, contacts{};
    float maxOffset{}; // largest tip displacement from the animated pose, in world metres
    bool reset{};
    float rmsSpeed{};     // RMS speed relative to the animated tips across this tick, m/s
    size_t separations{}; // active ordered layer constraints on the last projection
    size_t obstacles{};   // tip/scenery contacts on the last projection
    size_t mounts{};      // independent compliant attachments
    float maxShift{}, maxAngle{}; // peak pivot travel in world metres and rotation in degrees
    size_t surfaceContacts{}; // active cloth vertex and interior contacts on the last pass
    size_t sweepContacts{};   // swept particle contacts resolved across substeps
    size_t skinContacts{};    // weighted contacts on the last pass (first for rigidRig pressure)
    size_t softVertices{}, softSubsteps{}, softContacts{}; // last soft body manifold
    float maxDeflection{};    // largest collision-induced joint angle in degrees
    size_t surfaceImpulses{}, surfaceSweeps{}; // applied loads and inter-sample crossings over all substeps
    size_t supportImpulses{}; // paired contacts between weighted surfaces
    size_t trackedImpulses{}; // pressure impulses with a nonzero moment on a tracked joint
    size_t rigidReactions{}; // kinematic body loads reported by Jolt over all substeps
    size_t rigidBodies{}, constraints{}, rigidSubsteps{}; // jointed skeleton, excludes scenery and self-links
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
