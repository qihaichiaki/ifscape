#pragma once
#include "hull.hpp"

namespace ifscape {
class Assets;
namespace cloth {
// A compact subset of the parent stream. The original CPU mesh and rig
// need not stay resident. Pose sockets are shared with other attachments.
class HullSource {
  public:
    HullSource(Assets&, const Mesh&, const Cloth3D&);
    bool matches(const Mesh& mesh) const { return model_ == mesh.model && nodes_.values() == mesh.nodes.values(); }
    void fit(const Context&, const std::string& parent, Vec3 origin, std::vector<Hull>& result) const;

  private:
    struct Bind {
        std::string joint;
        Mat4 inverse;
    };
    struct Vertex {
        Vec3 position;
        Vec4 weights;
        std::array<uint32_t, 4> indices{};
        uint32_t groups{};
    };
    struct Morph {
        std::string node, target;
        std::vector<std::pair<uint32_t, Vec3>> deltas;
    };
    std::string model_;
    NodeRules3D nodes_;
    std::vector<std::string> pivots_;
    std::vector<Bind> bones_;
    std::vector<Vertex> vertices_;
    std::vector<Morph> morphs_;
};
} // namespace cloth
} // namespace ifscape
