#pragma once

#include <ifscape/ifscape.hpp>

namespace ifscape {
// One development replay request. Does not retain world, pose or asset references.
class PoseTrace {
  public:
    explicit PoseTrace(const Json& spec);
    Json sample(const Context& context, bool repeatedFrame) const;

  private:
    struct Probe {
        std::string tag, name, node;
        Vec3 offset;
    };
    struct Layout {
        std::vector<std::string> joints;
        std::vector<Probe> probes;
    };
    Layout layout(const Entity& actor) const;
    std::string id_;
    Layout explicit_;
    bool inferJoints_ = false, inferProbes_ = false;
    std::optional<uint16_t> mask_;
};
} // namespace ifscape
