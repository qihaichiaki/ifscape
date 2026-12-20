#pragma once
#include <ifscape/collision3d.hpp>
#include <span>

namespace ifscape {
// Narrow sphere queries for a batch of nearby particles. The cache is
// valid within one synchronized physics pose, never across game hooks.
class ParticleContacts {
  public:
    struct Contact {
        std::string_view body;
        Vec3 normal, velocity;
        float depth;
    };
    ParticleContacts(Collision3D, uint16_t mask, std::string_view owner, std::string_view parent);
    ~ParticleContacts();
    std::span<const Contact> query(Vec3 previous, Vec3 at, float radius);

  private:
    struct Item;
    const Physics& physics_;
    uint16_t mask_;
    std::string_view owner_, parent_;
    std::vector<Item> items_;
    std::vector<Contact> hits_;
    Vec3 low_{1.e30f}, high_{-1.e30f};
    void gather(Vec3 low, Vec3 high);
};
} // namespace ifscape
