#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {
// Only attached to an explicitly recorded game. Preserve event order (including
// sub-tick drags), compress consecutive fixed steps, and never sample the OS.
struct Recording {
    Recording(std::string initial,uint32_t initialSeed,Json data=Json::object())
        : scene(std::move(initial)),seed(initialSeed),arrival(std::move(data)) {}
    void tick() { ++frames; ++ticks; }
    uint64_t elapsed() const { return ticks; }
    void push(Json event) {
        if (frames) {
            events.push_back({{"op","advance"},{"frames",frames}});
            frames=0;
        }
        events.push_back(std::move(event));
    }
    Json exportScript() const {
        Json result={{"scene",scene},{"seed",seed},{"steps",events},
                     {"recordedTicks",ticks},{"recordedWith",version}};
        if (!arrival.empty()) result["arrival"]=arrival;
        if (frames) result["steps"].push_back({{"op","advance"},{"frames",frames}});
        return result;
    }
private:
    std::string scene;
    uint32_t seed{};
    Json arrival;
    uint64_t frames{},ticks{};
    Json events=Json::array();
};
} // namespace ifscape
