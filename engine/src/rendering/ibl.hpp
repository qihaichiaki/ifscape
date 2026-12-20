#pragma once
#include "graphics.hpp"
namespace ifscape::render {
struct IblLayout {
    static constexpr size_t headerBytes = 128, tableBytes = 64 * 64 * 4;
    std::array<float, 27> sh{};
    size_t bytes{};
    int edge{}, levels{};
};
IblLayout readIbl(const Bytes&, const std::string&);
} // namespace ifscape::render
