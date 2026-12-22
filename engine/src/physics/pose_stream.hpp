#pragma once
#include "physics/jolt.hpp"
#include <Jolt/Physics/StateRecorder.h>
#include <cstring>
#include <stdexcept>
#include <string>
#include <string_view>

namespace ifscape::jolt {
// Retain contacts and constraint impulses when actors interleave or rewind.
struct PoseStream final : JPH::StateRecorder {
    std::string bytes;
    std::string_view remaining;

    void WriteBytes(const void* src, size_t n) override {
        bytes.append(static_cast<const char*>(src), n);
    }
    void ReadBytes(void* dest, size_t n) override {
        if (n > remaining.size())
            throw std::runtime_error("incomplete Jolt snapshot");
        std::memcpy(dest, remaining.data(), n);
        remaining.remove_prefix(n);
    }
    bool IsEOF() const override { return remaining.empty(); }
    bool IsFailed() const override { return false; }
};
} // namespace ifscape::jolt
