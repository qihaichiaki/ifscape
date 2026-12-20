#pragma once
#include "field_grid.hpp"
#include <chrono>

namespace ifscape::render {
// Both baking paths work on the same frozen, isolated world.
struct ProbeRequest {
    ProbeRequest(const Context& source, const Json& settings);
    Bytes encode(std::span<FieldSample> points, Json& report) const;
    std::chrono::steady_clock::time_point start = std::chrono::steady_clock::now();
    Context c;
    glm::mat3 basis{1.f};
    FieldGrid grid;
    int bounces{};
    float exposure{};
};
} // namespace ifscape::render
