#pragma once
#include <ifscape/ifscape.hpp>
#include <array>

namespace ifscape::render {
struct CloudSeeds {
    static constexpr int cells = 16;
    std::array<Vec4, cells * cells * cells> offsets;
    CloudSeeds() {
        uint32_t seed = 0x50e17c83;
        const auto random = [&] {
            seed ^= seed << 13;
            seed ^= seed >> 17;
            seed ^= seed << 5;
            return float(seed >> 8) * (1.f / 16777216.f);
        };
        for (auto& v : offsets)
            for (int i = 0; i < 4; ++i)
                v[i] = random();
    }
    const Vec4& at(int x, int y, int z, int size) const {
        const int mask = size - 1;
        return offsets[((z & mask) * cells + (y & mask)) * cells + (x & mask)];
    }
};
} // namespace ifscape::render
