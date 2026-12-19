#pragma once
#include <ifscape/ifscape.hpp>
#include <span>

namespace ifscape {
// One vertical list. Layout and drawing stay in game code. Item IDs keep
// the focus stable when rows are inserted, removed or temporarily disabled.
struct MenuItem {
    std::string_view id;
    Rect bounds;
    bool enabled=true;
};
struct MenuEvent {
    bool changed{}, accepted{}, clicked{}, back{};
    int adjust{}; // -1 or +1 for horizontal changes, 0 otherwise
};
struct MenuCursor {
    std::string focus;
    int direction{}, delay{}; // repeat state at the 60 Hz simulation rate
    MenuEvent poll(const Input&,std::span<const MenuItem> items);
};
} // namespace ifscape
