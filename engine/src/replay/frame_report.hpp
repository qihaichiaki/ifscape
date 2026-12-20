#pragma once
#include "rendering/graphics.hpp"

namespace ifscape::diagnostics {
// Keep timing samples in native storage. JSON construction and distribution
// analysis happen after the measured interval.
struct FrameRecord {
    FrameSample render;
    double elapsed{}, update{};
    uint64_t frame{};
    uint32_t generation{};
    int draws{};
};

inline Json frameReport(const std::vector<FrameRecord>& records, const std::map<uint32_t, std::string>& scenes) {
    Json rows = Json::array();
    for (const auto& row : records) {
        const auto& render = row.render;
        Json phases = Json::object();
        for (size_t i = 0; i < render.count; ++i) {
            const auto& phase = render.phases[i];
            phases[phase.name] = Json::array({phase.cpuMs, render.gpuValid ? Json(phase.gpuMs) : Json(nullptr)});
        }
        rows.push_back({{"frame", row.frame},
                        {"generation", row.generation},
                        {"scene", scenes.at(row.generation)},
                        {"drawCalls", row.draws},
                        {"elapsedMs", row.elapsed},
                        {"updateMs", row.update},
                        {"waitMs", render.waitMs},
                        {"readbackMs", render.readbackMs},
                        {"phases", std::move(phases)}});
        if (const auto& m = render.memory; m.objects) {
            rows.back()["memory"] = {
                {"defaultBytes", m.current},      {"peakBytes", m.peak},    {"objects", m.objects},
                {"buffers", m.buffers},           {"textures", m.textures}, {"targets", m.targets},
                {"acceleration", m.acceleration}, {"upload", m.upload},     {"readback", m.readback}};
            if (m.budget) {
                rows.back()["memory"]["localBudget"] = m.budget;
                rows.back()["memory"]["localUsage"] = m.localUsage;
            }
        }
    }
    return {{"schema", "ifscape.frame-profile/1"},
            {"timestampBits", records.front().render.timestampBits},
            {"phaseColumns", Json::array({"cpuMs", "gpuMs"})},
            {"rows", std::move(rows)}};
}
} // namespace ifscape::diagnostics
