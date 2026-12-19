#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape::script2d {
// Translate snapshots at the Lua boundary. The simulation has no dependency
// on the VM and can be driven from native games and headless tests.
Json actions(const Input&, const Json& bindings, bool cancel);
Json menu(const Input&, const Json& previous, const Json& rows);
void lights(UI& ui, Color ambient, const Json& lights);
Json move(const Json& body, double dx, double dy, const Json& solids);
Json platformer(const Json& state, const Json& actions, const Json& solids, const Json& tuning);
Json clip(const Json& previous, const std::string& name, const Json& definition, int advance, bool restart);
Json follow(Context&, const Json& previous, Vec2 target, const Json& room, const Json& options);
} // namespace ifscape::script2d
