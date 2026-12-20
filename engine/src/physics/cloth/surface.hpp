#pragma once
#include "proxy.hpp"
#include "rendering/mesh_source.hpp"

namespace ifscape::cloth {
struct Surface {
    render::Box box;
    std::vector<float> data; // position, normal, tangent + handedness in primitive local space
    std::vector<uint32_t> point, index;
    std::vector<Vec2> uv;
    std::vector<Vec3> bindNormals;
    Mat4 node{1};
    bool tangents{};
    void deform(const Solver& solver, const Proxy& proxy);
};

class HullSource;
class Instance {
  public:
    std::vector<Surface> parts;
    Solver solver;
    Proxy proxy;
    uint64_t owner;
    std::string model;
    std::shared_ptr<const Cloth3D> input;
    std::shared_ptr<const HullSource> hulls;
    Instance(Assets&, const Entity&);
    void step(const Context&, Assets&, const Entity&, float dt);
};

void update(Context&, Assets&, float dt);
} // namespace ifscape::cloth
