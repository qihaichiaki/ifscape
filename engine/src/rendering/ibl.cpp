#include "ibl.hpp"
#include <cmath>
#include <cstring>
#include <stdexcept>
namespace ifscape::render {
namespace {
uint32_t word(const Bytes& data, size_t offset) {
    uint32_t result;
    std::memcpy(&result, data.data() + offset, sizeof(result));
    return result;
}
} // namespace
IblLayout readIbl(const Bytes& data, const std::string& file) {
    constexpr auto headerBytes = IblLayout::headerBytes, tableBytes = IblLayout::tableBytes;
    auto require = [&](bool ok) {
        if (!ok)
            throw std::runtime_error(file + ": invalid or truncated Ifscape .ibl map");
    };
    require(data.size() >= headerBytes + tableBytes && !std::memcmp(data.data(), "IFIBL001", 8));
    const auto edge = word(data, 8);
    require(edge >= 16 && edge <= 512 && (edge & (edge - 1)) == 0 && word(data, 16) == 64);
    IblLayout map;
    map.edge = int(edge);
    map.levels = 0;
    std::memcpy(map.sh.data(), data.data() + 20, 27 * sizeof(float));
    for (float x : map.sh)
        require(std::abs(x) <= 1.e6f);
    for (auto n = edge; n; n >>= 1) {
        map.bytes += size_t(n) * n * 6 * 8;
        ++map.levels;
    }
    require(data.size() == headerBytes + tableBytes + map.bytes && word(data, 12) == uint32_t(map.levels));
    // Reject negative, infinite or NaN binary16 radiance before GPU upload.
    for (size_t i = headerBytes + 1; i < data.size(); i += 2)
        require(data[i] < 0x7c);
    return map;
}
} // namespace ifscape::render
