#pragma once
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
inline float number(const Json& data, const char* key, float fallback, float min, float max) {
    const auto i = data.find(key);
    if (i == data.end())
        return fallback;
    if (!i->is_number() || !(i->get<float>() >= min && i->get<float>() <= max))
        throw std::invalid_argument(std::string("spring3D out of range: ") + key);
    return i->get<float>();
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
