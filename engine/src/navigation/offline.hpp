#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape::navigation {
// A replay diagnostic. The map owned by gameplay is never consulted or edited.
Json offline(const World& world, const Json& step);
} // namespace ifscape::navigation
