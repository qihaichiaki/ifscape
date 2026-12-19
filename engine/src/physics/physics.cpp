#include "plane.hpp"
#include "space.hpp"
#include <algorithm>

namespace ifscape {
Physics::Physics() = default;
Physics::~Physics() = default;
void Physics::sync(World& world) {
    world.validatePhysics();
    if (!plane_ || !space_) {
        for (const auto& [id,e] : world.entities()) {
            if (e.body2d && !plane_) plane_ = std::make_unique<Plane>();
            if (e.body3d && !space_) space_ = std::make_unique<Space>();
        }
    }
    if (plane_) plane_->sync(world);
    if (space_) space_->sync(world);
}
void Physics::step(World& world,std::vector<Contact>& contacts) {
    sync(world);
    contacts.clear();
    if (plane_) plane_->simulate(world,contacts);
    if (space_) space_->simulate(world,contacts);
    for (auto& c : contacts) if (c.b<c.a) c.a.swap(c.b);
    std::sort(contacts.begin(),contacts.end(),[](const auto& a,const auto& b){
        return std::tie(a.a,a.b)<std::tie(b.a,b.b);
    });
}
std::optional<Hit> Physics::raycast(Vec3 origin,Vec3 direction,float distance,const std::string& ignore,uint16_t mask) const {
    return space_ ? space_->raycast(origin,direction,distance,ignore,mask) : std::nullopt;
}
size_t Physics::count() const {
    return (space_ ? space_->items.size() : 0) + (plane_ ? plane_->items.size() : 0);
}
} // namespace ifscape
