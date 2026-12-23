#pragma once
#include <cstdint>

namespace ifscape::articulation {
struct PartFilter {
    uint32_t parts{}, unlessParts{}, anyParts{};
    bool active(uint32_t disabled) const {
        return !(parts & disabled) && (unlessParts & disabled) == unlessParts && (!anyParts || (anyParts & ~disabled));
    }
};
} // namespace ifscape::articulation
