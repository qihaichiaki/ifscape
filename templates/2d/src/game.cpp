#include <ifscape/ifscape.hpp>
#include <algorithm>
#include <cmath>

namespace ifscape {
namespace {
class Drift final : public Game {
    void start(Context& ctx) override {
        ctx.state["score"] = 0;
    }

    void update(Context& ctx, float) override {
        auto& player = ctx.world.get("pilot");
        const auto& keys = ctx.input;
        if (keys.pressed("R")) ctx.reset();
        Vec2 axis{
            int(keys.held("RIGHT") || keys.held("D")) - int(keys.held("LEFT") || keys.held("A")),
            int(keys.held("DOWN") || keys.held("S")) - int(keys.held("UP") || keys.held("W"))
        };
        player.body2d->velocity = axis * ctx.config.value("speed", 360.f) / std::max(1.f, glm::length(axis));
        if (axis.x != 0) player.sprite->flipX = axis.x < 0;
    }

    void afterPhysics(Context& ctx, float) override {
        auto& pos = ctx.world.get("pilot").position;
        pos.x = std::clamp(pos.x, 48.f, ctx.width - 48.f);
        pos.y = std::clamp(pos.y, 150.f, ctx.height - 120.f);
        for (auto id : {"one", "two", "three"}) {
            auto* star = ctx.world.find(id);
            if (!star || !ctx.touching("pilot", id)) continue;
            for (int i = 0; i < 18; ++i) {
                Particle p;
                p.position = star->position;
                p.velocity = {ctx.random(-150, 150), ctx.random(-150, 150), 0};
                p.color = hex("#ffda90");
                p.life = ctx.random(.3f, .8f);
                p.size = 18;
                ctx.emit(p);
            }
            ctx.world.destroy(id);
            ctx.state["score"] = ctx.state.at("score").get<int>() + 1;
        }
    }

    void draw(Context& ctx) override {
        int score = ctx.state.at("score");
        const Rect area = ctx.screen().inset(0, 52);
        ctx.ui.text(score == 3 ? "星光收集完成" : "收集三颗星光", area.at({.5f, 0}), 36, hex("#fff6da"), Align::Center);
        ctx.ui.bar(area.anchor({.5f, 0}, {240, 8}, {0, 63}), score / 3.f, hex("#ffcf76"), hex("#324565"), 4);
        ctx.ui.text("方向键或 WASD 移动     R 重新开始", area.at({.5f, 1}) - Vec2(0, 33), 23, hex("#c0deed"), Align::Center);
    }
};
} // namespace

std::unique_ptr<Game> createGame() { return std::make_unique<Drift>(); }
} // namespace ifscape
