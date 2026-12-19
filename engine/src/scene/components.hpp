#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape::scene {
// Use the same component schema in scenes, runtime scripts and observation.
// Patches reject unknown keys and commit only after checking the whole value.
template<class T> Json snapshot(const T& value);
template<class T> void patch(T& value, const Json& fields);
} // namespace ifscape::scene
