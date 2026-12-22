#include "jolt.hpp"
#include <Jolt/Core/Factory.h>
#include <Jolt/RegisterTypes.h>
#include <cstdarg>
#include <cstdio>

namespace ifscape::jolt {
namespace {
void trace(const char* format, ...) {
    va_list args;
    va_start(args, format);
    std::vfprintf(stderr, format, args);
    va_end(args);
    std::fputc('\n', stderr);
}
struct Runtime {
    const bool owns = !JPH::Factory::sInstance;
    const JPH::TraceFunction previous = JPH::Trace;
    Runtime() {
        if (owns) {
            JPH::RegisterDefaultAllocator();
            JPH::Trace = trace;
            JPH::Factory::sInstance = new JPH::Factory();
            JPH::RegisterTypes();
        }
    }
    ~Runtime() {
        if (owns) {
            JPH::UnregisterTypes();
            delete JPH::Factory::sInstance;
            JPH::Factory::sInstance = nullptr;
            JPH::Trace = previous;
        }
    }
};
} // namespace
void initialize() {
    static Runtime runtime;
}
} // namespace ifscape::jolt
