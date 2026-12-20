#pragma once
#include <ifscape/footing3d.hpp>
#include <glm/trigonometric.hpp>
#include <cmath>
#include <utility>

namespace ifscape::animation {
// The observer's long ray and a gameplay sole query see the same kind of
// contact only within this narrow band. A heel below the stair should not
// win against a planted forefoot, regardless of probe enumeration order.
inline void considerContact(std::optional<FootContact3D>& best, const FootContactQuery3D& query, std::string_view name,
                            Vec3 sole, Hit&& hit) {
    constexpr float tie = .00001f;
    const float gap = sole.y - hit.point.y;
    if (gap < -query.above - tie || gap > query.below + tie || hit.normal.y < std::cos(glm::radians(query.slope)))
        return;
    if (best) {
        const float difference = std::abs(gap) - std::abs(best->gap);
        if (difference > tie || (difference >= -tie && name >= best->probe))
            return;
    }
    best = FootContact3D{std::move(hit), name, sole, Vec3(0), gap};
}
} // namespace ifscape::animation
