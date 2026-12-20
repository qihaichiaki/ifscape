#pragma once
#include <ifscape/footing3d.hpp>

// One surface description for Lua rays, controller support and pose markers.
namespace ifscape::scene {
inline void surfaceLayers(Json& result, const SurfaceMix3D& mix, const char* label = "surface",
                          const char* weights = "layers") {
    if (!mix)
        return;
    result[label] = std::string(mix.dominant());
    auto& table = result[weights] = Json::object();
    for (int i = 0; i < 4 && i < int(mix.names->size()); ++i)
        table[mix.names->at(i)] = mix.weights[i];
}
inline Json raySurface(const Hit& hit) {
    Json result = {{"id", hit.id},
                   {"point", {hit.point.x, hit.point.y, hit.point.z}},
                   {"normal", {hit.normal.x, hit.normal.y, hit.normal.z}},
                   {"distance", hit.distance}};
    if (hit.triangle >= 0) {
        result["triangle"] = hit.triangle;
        result["material"] = hit.material;
        surfaceLayers(result, hit.surface);
    }
    return result;
}
inline Json footContact(const FootContact3D& contact) {
    auto result = raySurface(contact.hit);
    result["probe"] = std::string(contact.probe);
    result["sole"] = {contact.sole.x, contact.sole.y, contact.sole.z};
    result["localPoint"] = {contact.localPoint.x, contact.localPoint.y, contact.localPoint.z};
    result["gap"] = contact.gap;
    return result;
}
} // namespace ifscape::scene
