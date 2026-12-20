#pragma once
#include "rendering/graphics.hpp"
#include <stdexcept>

namespace ifscape::playtest {
// Reuse the study pass. Only the requested texels leave the player. In
// particular, do not serialize the other derivative lanes or driver padding.
inline Json samplePixels(Graphics& graphics, const Context& view, int width, int height, const Json& request,
                         const std::function<void()>& draw) {
    if (!request.is_array() || request.empty() || request.size() > 16)
        throw std::invalid_argument("observe needs 1 to 16 surface pixels");
    std::vector<std::array<int, 2>> points;
    for (const auto& p : request) {
        if (!p.is_array() || p.size() != 2 || !p[0].is_number_integer() || !p[1].is_number_integer() || p[0] < 0 ||
            p[1] < 0 || p[0] >= width || p[1] >= height)
            throw std::invalid_argument("expected integer pixel coordinates inside the render target");
        points.push_back({p[0].get<int>(), p[1].get<int>()});
    }
    Json result;
    graphics.surfaceCapture(view, points, draw, [&](const Json& info, std::span<const uint8_t> bytes) {
        constexpr size_t texels[] = {8, 8, 8, 8, 8, 8, 8, 8}; // ifscape.surfaces/2, bytes in plane order
        const auto& planes = info.at("planes");
        if (info.at("schema") != "ifscape.surfaces/2" || (!planes.empty() && planes.size() != std::size(texels)))
            throw std::runtime_error("unsupported surface plane format");
        Bytes packed;
        for (size_t k = 0; k < planes.size(); ++k) {
            const auto base = planes[k].at(0).get<size_t>();
            const auto pitch = planes[k].at(1).get<size_t>();
            for (size_t i = 0; i < points.size(); ++i) {
                const auto source =
                    info.contains("sourcePixels") ? info.at("sourcePixels").at(i).get<std::array<int, 2>>() : points[i];
                const auto offset = base + (source[1] % 2) * pitch + (i * 2 + source[0] % 2) * texels[k];
                if (offset > bytes.size() || texels[k] > bytes.size() - offset)
                    throw std::runtime_error("invalid surface readback");
                packed.insert(packed.end(), bytes.data() + offset, bytes.data() + offset + texels[k]);
            }
        }
        result = info;
        result.erase("planes");
        result["width"] = width;
        result["height"] = height;
        result["pixels"] = request;
        result["readbackBytes"] = bytes.size();
        result["packed"] = std::move(packed);
    });
    return result;
}
} // namespace ifscape::playtest
