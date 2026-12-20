#pragma once
#include <ifscape/animation3d.hpp>

namespace ifscape::animation {
// Both reach solvers use the same animated two-bone chain and retain
// the authored tip rotation. Only the contact point is in world space.
struct ContactLimb {
    size_t root;
    Vec3 offset;
    glm::dvec3 contact, baseline, fallback;
    double minimum, maximum;
};

struct ContactSpace {
    const Context& context;
    const std::string& id;
    const std::string& model;
    const Rig& rig;
    glm::dmat3 basis, inverse;
    glm::dvec3 origin;

    ContactSpace(const Context&, const std::string&);
    glm::dvec3 local(glm::dvec3 p) const { return inverse * (p - origin); }
    bool inside(size_t root, size_t tip) const;
    ContactLimb limb(const auto& target, const Mesh* preview = nullptr) const {
        return readLimb(target.node, target.point, target.offset, target.root, target.joint, preview);
    }

  private:
    ContactLimb readLimb(const std::string& node, const std::string& point, Vec3 offset, const std::string& root,
                         const std::string& joint, const Mesh* preview) const;
};
} // namespace ifscape::animation
