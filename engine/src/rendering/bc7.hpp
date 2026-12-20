#pragma once
#include "graphics.hpp"

namespace ifscape::render::bc7 {
inline constexpr std::string_view folder = "engine/cooked/textures/";
inline constexpr size_t header = 148;
struct Level {
    int width, height;
    size_t offset, size;
};
std::vector<Level> layout(const Bytes& data);

struct Index {
    std::map<std::string, std::string> files;
    std::set<std::string> fallback, failed;
    std::string error;
    void load(const Assets&);
    const std::string* lookup(const std::string& name) const;
};
} // namespace ifscape::render::bc7
