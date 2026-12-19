#pragma once
#include "runtime/gamepads.hpp"

namespace ifscape {
// GLFW 3.4 maps XInput and known DirectInput controllers. Keep the adapter
// independent of window creation so tests can exercise hotplug and axis order.
template<class State,class Read>
Gamepads::Devices glfwGamepads(Read read) {
    Gamepads::Devices devices{};
    // GLFW A B X Y LB RB Back Start Guide LS RS Up Right Down Left
    // -> W3C Standard Gamepad indices. Both Y axes already point down.
    constexpr unsigned order[]={0,1,2,3,4,5,8,9,16,10,11,12,15,13,14};
    for (size_t i=0;i<devices.size();++i) {
        State state{};
        if (!read(int(i),&state)) continue;
        static_assert(std::size(order)==sizeof(state.buttons) && sizeof(state.axes)==6*sizeof(float));
        auto& raw=devices[i];
        raw.connected=1;
        for (size_t j=0;j<std::size(order);++j) if (state.buttons[j]) raw.buttons|=1u<<order[j];
        const auto* a=state.axes;
        raw.lx=a[0]; raw.ly=a[1]; raw.rx=a[2]; raw.ry=a[3];
        raw.lt=(a[4]+1)*.5f; raw.rt=(a[5]+1)*.5f;
    }
    return devices;
}
} // namespace ifscape
