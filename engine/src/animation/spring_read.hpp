#pragma once
#include "physics/part_filter.hpp"
#include <ifscape/ifscape.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape::animation::spring_read {
inline void fields(const Json& data, std::initializer_list<std::string_view> keys) {
    if (!data.is_object())
        throw std::invalid_argument("spring3D expected an object");
    for (const auto& [key, value] : data.items())
        if (std::find(keys.begin(), keys.end(), key) == keys.end())
            throw std::invalid_argument("unknown spring3D field: " + key);
}
inline articulation::PartFilter partFilter(const Json& data) {
    const auto mask = [&](const char* key) -> uint32_t {
        const auto i = data.find(key);
        if (i == data.end())
            return 0;
        if (!i->is_number_integer() || i->get<uint64_t>() > UINT32_MAX)
            throw std::invalid_argument(std::string("rigidRig expected unsigned part mask: ") + key);
        return i->get<uint32_t>();
    };
    articulation::PartFilter filter{mask("parts"), mask("unlessParts"), mask("anyParts")};
    if ((filter.parts & filter.unlessParts) || (filter.anyParts && !(filter.anyParts & ~filter.unlessParts)))
        throw std::invalid_argument("rigidRig conflicting part masks");
    return filter;
}
inline float number(const Json& data, const char* key, float fallback, float min, float max) {
    const auto i = data.find(key);
    if (i == data.end())
        return fallback;
    if (!i->is_number() || !(i->get<float>() >= min && i->get<float>() <= max))
        throw std::invalid_argument(std::string("spring3D out of range: ") + key);
    return i->get<float>();
}
inline Vec3 point(const Json& value) {
    if (!value.is_array() || value.size() != 3)
        throw std::invalid_argument("spring3D expected a local [x,y,z]");
    Vec3 p(0);
    for (int i = 0; i < 3; ++i) {
        if (!value[i].is_number() || !(std::abs(value[i].get<float>()) <= 1.e6f))
            throw std::invalid_argument("spring3D expected a finite coordinate within +/-1e6");
        p[i] = value[i].get<float>();
    }
    return p;
}
inline Vec3 axes(const Json& item, const char* key, Vec3 fallback, float lo, float hi) {
    const auto it = item.find(key);
    if (it == item.end())
        return fallback;
    const auto v = it->is_number() ? Vec3(it->get<float>()) : point(*it);
    if (!glm::all(glm::greaterThanEqual(v, Vec3(lo))) || !glm::all(glm::lessThanEqual(v, Vec3(hi))))
        throw std::invalid_argument(std::string("spring3D invalid mount components: ") + key);
    return v;
}

inline int count(const Json& data, const char* key, int fallback) {
    const auto n = number(data, key, float(fallback), 1, 8);
    if (std::floor(n) != n)
        throw std::invalid_argument(std::string("spring3D expected integer: ") + key);
    return int(n);
}
inline float rowValue(const Json& data, const char* key, size_t i, size_t n, float fallback, float maximum) {
    const auto it = data.find(key);
    if (it == data.end() || !it->is_array())
        return number(data, key, fallback, 0, maximum);
    if (it->size() != n)
        throw std::invalid_argument(std::string("spring3D expected one value per driven row: ") + key);
    const auto& value = it->at(i);
    if (!value.is_number() || !(value.get<float>() >= 0 && value.get<float>() <= maximum))
        throw std::invalid_argument(std::string("spring3D invalid row value: ") + key);
    return value.get<float>();
}
} // namespace ifscape::animation::spring_read
