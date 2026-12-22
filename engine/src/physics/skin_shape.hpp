#pragma once
#include <ifscape/ifscape.hpp>
#include <Jolt/Jolt.h>
#include <Jolt/Geometry/AABox.h>
#include <array>
#include <span>
#include <optional>

namespace ifscape::articulation {
// A consistently wound, animated support surface. Topology and BVH are
// immutable. The refit is private to the actor and sampled substep.
class SkinShape {
  public:
    using Face = std::array<unsigned, 3>;
    using Bounds = JPH::AABox;
    struct Hit {
        Face face{};
        Vec3 normal{0}, barycentric{0};
        float depth{};
    };
    SkinShape(std::span<const Vec3> rest, std::span<const Face> faces);
    void refit(std::span<const Vec3> points, std::vector<Bounds>& bounds) const;
    void contacts(std::span<const Vec3> points, std::span<const Bounds> bounds, std::span<const Vec3> probes,
                  std::vector<Hit>& hits, float radius, float thickness, std::optional<Vec3> inside = {},
                  bool reverse = false) const;

  private:
    Hit project(std::span<const Vec3> points, std::span<const Bounds> bounds, Vec3 point, float radius, float thickness,
                Vec3 inside, bool reverse) const;
    Hit contact(std::span<const Vec3> points, std::span<const Bounds> bounds, Vec3 point, float radius,
                float thickness) const;

    struct Node {
        unsigned first, count, right, skip;
    };
    std::vector<Node> nodes;
    std::vector<Face> triangles;
    size_t vertices{};
};
} // namespace ifscape::articulation
