#include <ifscape/ifscape.hpp>
#include <stdexcept>

namespace ifscape {
namespace {
// Script-only projects use this host instead of defining createGame().
struct ScriptGame final : Game {
    void start(Context& ctx) override {
        if (!ctx.scripted()) throw std::invalid_argument("game.json: missing script in a Lua-only player");
    }
    void update(Context&, float) override {}
};
} // namespace

std::unique_ptr<Game> createGame() { return std::make_unique<ScriptGame>(); }
} // namespace ifscape
