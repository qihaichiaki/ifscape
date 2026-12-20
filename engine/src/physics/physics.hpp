#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {
class Physics {
public:
    Physics();
    ~Physics();
    Physics(const Physics&) = delete;
    Physics& operator=(const Physics&) = delete;
    void sync(World& world);
    void step(World& world, std::vector<Contact>& contacts);
    std::optional<Hit> raycast(Vec3 start, Vec3 direction, float length, const std::string& ignore = {},
                               uint16_t mask = 0xffff) const;
    size_t count() const;
    void describeMeshes(const World& world, Json& resources) const;

  private:
    friend class Collision3D;
    friend class ParticleContacts;
    struct Plane;
    struct Space;
    std::unique_ptr<Plane> plane_;
    std::unique_ptr<Space> space_;
};
} // namespace ifscape
