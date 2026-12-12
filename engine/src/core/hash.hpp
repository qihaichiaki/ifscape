#pragma once
#include <string>
#include <string_view>

namespace ifscape {
// Hex digest of the exact file bytes, shared by native, Web and the Python tools.
std::string sha256(std::string_view bytes);
} // namespace ifscape
