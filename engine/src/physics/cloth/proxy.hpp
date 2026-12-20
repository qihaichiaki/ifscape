#pragma once
#include "solver.hpp"

namespace ifscape::cloth {
// Each point of the visual surface binds to three local frames in a coarser
// simulation. Split UVs may share one position and keep distinct normals.
class Proxy {
  public:
    struct Sample {
        Vec3 at;
        glm::mat3 rotation;
    };
    std::vector<Sample> posed;
    float gap{};
    void bind(const Solver&, std::span<const Vec3> visual);
    void deform(const Solver&);

  private:
    struct Joint {
        uint32_t neighbor;
        glm::mat3 inverse;
        Vec3 current;
        glm::mat3 rotation;
    };
    struct Link {
        Face ids;
        Vec3 weights, query, offset;
    };
    std::vector<Joint> joints_;
    std::vector<Link> links_;
};
} // namespace ifscape::cloth
