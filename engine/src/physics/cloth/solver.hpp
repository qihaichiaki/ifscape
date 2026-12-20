#pragma once
#include <ifscape/ifscape.hpp>
#include <array>
#include <span>
#include "hull.hpp"

namespace ifscape::cloth {
using Face = std::array<uint32_t, 3>;
struct Obstacle {
    Vec3 a, b;
    float radius;
};
struct Anchor {
    glm::mat3 basis{1};
    Vec3 origin{0};
    std::vector<Obstacle> obstacles; // relative to origin
    std::vector<Hull> hulls;
};
class Solver {
  public:
    struct Point {
        Vec3 at, last, v, normal, carried;
        float inverseMass;
    };
    std::vector<Vec3> rest;
    std::vector<Face> faces;
    std::vector<Point> points;
    void move(const Cloth3D&, Anchor target, Vec2 wind, float time, float dt);
    Json inspect(std::optional<size_t> point) const;
    void contacts(Json& result, const Cloth3D& spec) const;
    const Anchor& frame() const { return frame_; }

  private:
    struct Distance {
        uint32_t a, b;
        float length, lambda;
    };
    struct Hinge {
        uint32_t a, b, p, q;
        float angle;
    };
    void reset(const Cloth3D&);
    void normals();
    void integrate(const Cloth3D&, const glm::mat3& pins, Vec3 wind, float time, float h);
    void solve(const Cloth3D&, float h);
    void collide(const Cloth3D&, const Anchor&, const Anchor&, float from, float to, float h);
    void deriveTethers();
    Anchor frame_;
    std::vector<Distance> edges_, tethers_;
    std::vector<Hinge> hinges_;
    unsigned fixed_{}, resets_{}, contacts_{};
    double mass_{};
};
} // namespace ifscape::cloth
