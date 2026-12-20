#pragma once
#include "ifscape/ifscape.hpp"
#include <glm/gtc/quaternion.hpp>
#include <array>

namespace ifscape::cloth {
// A 98-plane discrete oriented polytope. Projection distances use
// world metres in a rotating joint frame, even for scaled characters.
struct Hull {
    static constexpr size_t axes = 49;
    std::array<Vec2, axes> range;
    glm::quat rotation;
    Vec3 pivot;
    unsigned samples;
    void begin(const Mat4& joint);
    void add(Vec3 local);
    float depth(Vec3 at, float thickness) const;
#ifdef IFSCAPE_DEV
    Json vertices(Vec3 origin, float thickness) const;
#endif
};

struct HullStep {
    struct Contact {
        Vec3 normal, ride;
        float depth;
    };
    glm::mat3 before, after;
    Vec3 pivot0, pivot1;
    std::array<Vec2, Hull::axes> start, end;
    void prepare(const Hull& u, const Hull& v, float from, float to, Vec3 delta, float thickness);
    bool project(Vec3 previous, Vec3 at, bool sweep, Contact& hit) const;
    float clearance(Vec3 at, Vec3 direction, float limit) const;
};
} // namespace ifscape::cloth
