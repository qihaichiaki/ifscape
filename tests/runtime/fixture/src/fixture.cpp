#include <ifscape/ifscape.hpp>

// Independent regression fixture based on the 0.1.0 review's controls:
// two sleeping actors are compared to two actors nudged by 0.01 pixel.
namespace ifscape {
namespace {
class Edges final : public Game {
    void start(Context& ctx) override {
        if (ctx.world.name!="empty") return;
        int i=0;
        for (const char* name:{"drop","overlap","nudged","nudgedOverlap"}) {
            auto& actor=ctx.world.create(name);
            actor.position={float(64+80*i++),100,0};
            auto& body=actor.body2d.emplace();
            body.type="dynamic"; body.gravityScale=0;
        }
    }
    void update(Context& ctx,float) override {
        World& w=ctx.world;
        if (w.name!="empty") return;
        if (ctx.frame==90) {
            w.get("drop").body2d->gravityScale=1;
            w.get("nudged").body2d->gravityScale=1;
            for (const char* name:{"overlap","nudgedOverlap"}) {
                auto& trigger=w.create(std::string(name)+"Zone");
                trigger.position=w.get(name).position;
                trigger.body2d.emplace().sensor=true;
            }
            w.get("nudged").position.x+=.01f;
            w.get("nudgedOverlap").position.x+=.01f;
        }
        if (ctx.input.pressed("C")) w.create("prop").mesh.emplace().model="@cube";
        if (ctx.input.pressed("D")) w.destroy("prop");
    }
    void afterPhysics(Context& ctx,float) override {
        if (ctx.frame>=90) {
            ctx.state["trigger"]=ctx.touching("overlap","overlapZone");
            ctx.state["control"]=ctx.touching("nudgedOverlap","nudgedOverlapZone");
        }
    }
};
}
std::unique_ptr<Game> createGame() { return std::make_unique<Edges>(); }
} // namespace ifscape
