// Native control for the script benchmark. The same scene, keys, state and branch
// run through Game::update, without Lua VM calls or JSON/Lua conversion.
#include <ifscape/ifscape.hpp>
#include <algorithm>

namespace ifscape {
namespace {
constexpr const char* gates[] = {"first","second","third"};
class Pulse final : public Game {
    void start(Context& c) override {
        c.state = {{"phase","ready"},{"score",0},{"target",c.config.at("target")}};
        for (auto id:gates) c.state["entities"][id]={{"points",0}};
    }

    void update(Context& c,float) override {
        if (c.input.pressed("R")) { c.reset(); return; }
        if (!c.input.held("RIGHT")) return;
        auto& state=c.state;
        auto& phase=state["phase"];
        if (phase=="won" || phase=="missed") return;
        phase="running";
        auto& x=c.world.get("pulse").position.x;
        x=std::min(1152.f,x+c.config.at("stride").get<float>());
        for (auto id:gates) {
            auto& points=state["entities"][id]["points"];
            auto& e=c.world.get(id);
            if (points==0 && x>=e.position.x) {
                points=c.input.held("SPACE")?2:1;
                state["score"]=state["score"].get<int>()+points.get<int>();
                e.sprite->color=hex(points>1?"#66edd1":"#ffb064");
            }
        }
        if (x==1152) phase=state["score"]>=state["target"]?"won":"missed";
    }
};
} // namespace

std::unique_ptr<Game> createGame() { return std::make_unique<Pulse>(); }
} // namespace ifscape
