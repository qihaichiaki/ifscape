#pragma once
#include <ifscape/animation3d.hpp>

namespace ifscape {
namespace animation {
struct Graph;
}

// Immutable evidence captured when the rule fired. Values remain readable
// after the fade completes and even if the inputs change.
struct AnimationTransition3D {
    std::string rule, from, to;
    Json inputs = Json::object();
    double fromPhase = 0, fromSeconds = 0, startPhase = 0, duration = 0;
    double minEventWeight = 0;
    bool interrupted = false, finished = false;
    bool inertial = false; // outgoing pose carries its measured velocity into the fade
    std::optional<AnimationEvent3D> event;
};

struct AnimationGraphFrame3D : AnimationFrame3D {
    std::string state;
    double elapsed = 0;
    bool entered = false; // one tick, also true for initial entry
    float fadeWeight = 1; // target contribution, independent of 1D gait weight
    size_t suppressedEvents = 0;
    std::shared_ptr<const AnimationTransition3D> lastTransition;
};

// Compile once per model. Each mesh owns independent playback, including
// resume bookmarks and the live source of an interruptible transition.
class AnimationGraph3D {
  public:
    AnimationGraph3D(const Context& c, const std::string& model, const Json& graph);
    AnimationGraphFrame3D step(const Context& c, Mesh& mesh, const Json& inputs = Json::object(),
                               double seconds = 1. / 60) const;
    static std::optional<AnimationGraphFrame3D> inspect(const Mesh& mesh);
    static void reset(Mesh& mesh) { mesh.graph.reset(); }
    size_t size() const;

  private:
    std::shared_ptr<const animation::Graph> graph_;
};

} // namespace ifscape
