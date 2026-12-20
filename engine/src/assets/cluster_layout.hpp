#pragma once
#include <bit>
#include <cstdint>

namespace ifscape::clusters {
using U = uint32_t;
inline constexpr U signature = 0x31434649u; // IFC1
struct Header {
    U magic, vertices, original, groups, clusters, indices, depth, stamp;
};
struct Group {
    float x, y, z, r, error;
    U level, first, count;
};
struct Cluster {
    float x, y, z, r;
    U group, child, start, count;
};
static_assert(sizeof(Header) == 32 && sizeof(Group) == 32 && sizeof(Cluster) == 32);

// A re-export may preserve primitive extras while rewriting positions or
// indices. Detect a stale hierarchy even when both counts stayed the same.
struct Stamp {
    U value = 2166136261u;
    void add(U word) { value = (value ^ word) * 16777619u; }
    void vertex(float x, float y, float z) {
        add(std::bit_cast<U>(x));
        add(std::bit_cast<U>(y));
        add(std::bit_cast<U>(z));
    }
};
} // namespace ifscape::clusters
