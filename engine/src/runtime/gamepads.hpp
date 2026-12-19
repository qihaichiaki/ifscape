#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {
// Both hosts supply W3C standard button bit positions and six raw axes.
// No hardware identifier or per-device mapping escapes this boundary.
class Gamepads {
public:
    static constexpr int keySource=-1; // distinct from replay keys and OS key codes
    struct Raw {
        uint32_t connected{}, buttons{};
        float lx{}, ly{}, rx{}, ry{}, lt{}, rt{};
    };
    using Devices = std::array<Raw,16>;
    void suspend() { resuming_=true; }
    // Studio queues the returned changes alongside keyboard and pointer input.
    // Interactive players apply the exact same samples directly.
    void poll(Input& input,const Devices& devices,Json* changes=nullptr);
#ifndef IFSCAPE_RELEASE
    static void replay(Input& input,const Json& step);
    static void validate(const Json& step);
#endif
private:
    struct Seat {
        int device=-1;
        uint32_t blocked{};
    };
    std::array<Seat,Input::maxGamepads> seats_{};
    bool resuming_{};
    static Gamepad sample(const Raw& raw,Seat& seat,bool resuming);
    static void apply(Input& input,unsigned player,Gamepad value,Json* changes);
};
} // namespace ifscape
