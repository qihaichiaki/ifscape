#pragma once

#include "assets/assets.hpp"

namespace ifscape {
// One VM per script-enabled session. All calls run on the runtime thread.
struct Script {
    Script(Assets& data, const std::string& entry);
    ~Script();
    Script(const Script&) = delete;
    Script& operator=(const Script&) = delete;
    void call(const char* hook, Context& ctx);
    Json inspect() const;
    static uint64_t liveCount();
    static uint64_t liveBytes();
private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};
} // namespace ifscape
