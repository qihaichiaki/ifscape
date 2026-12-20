#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {

// Distance, seconds or an arbitrary scalar can drive a sequence. Sampling is
// stateless, so a seek or rewind gives the same answer as sequential playback.
// Independent tracks are optional. Missing fields inherit the prior key, then
// the world at construction. This never changes entities or gameplay state.
class Sequence3D {
public:
    Sequence3D(const World& initial, const Json& keys);
    float begin() const { return start_; }
    float end() const { return end_; }
    size_t size() const { return size_; }
    void sample(World& world, float at) const;
    // Previous shot's authored endpoint, only at an exact cut. sample()
    // returns the new shot there, independent of playback direction.
    std::optional<Camera3D> cutFrom(float at) const;

  private:
    enum class Ease { Hold, Linear, Smooth, Spline };
    template<class T> struct Key { float at; Ease ease; T value; };
    template<class T> static T evaluate(const std::vector<Key<T>>& track, float at);
    std::vector<Key<Environment>> light_;
    std::vector<Key<Camera3D>> camera_;
    std::vector<Key<Ocean>> sea_;
    float start_{}, end_{};
    size_t size_{};
};
} // namespace ifscape
