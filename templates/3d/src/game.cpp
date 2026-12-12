#include <ifscape/ifscape.hpp>
#include <cmath>

namespace ifscape {
namespace {
class Lamps final : public Game {
    void start(Context& ctx) override {
        ctx.state = {{"lit", 0}, {"solved", false}};
    }

    void update(Context& ctx, float) override {
        if (ctx.input.pressed("R")) ctx.reset();
        int lit = ctx.state.at("lit");
        for (int i = 0; i < 3; ++i) {
            const auto key = std::to_string(i + 1);
            auto& lamp = ctx.world.get("lamp" + key);
            lamp.position.y = 1.7f + .1f * std::sin(2.f * float(ctx.time) + i);
            Vec2 pixel = Vec2(ctx.project(lamp.position));
            if (ctx.input.pressed(key) || ctx.clicked({pixel.x - 62, pixel.y - 62, 124, 124})) {
                lit ^= 1 << i;
            }
            const bool on = (lit & (1 << i)) != 0;
            lamp.mesh->color = hex(on ? "#ffce75" : "#35536c");
            lamp.mesh->emissive = on ? ctx.config.value("glow", .9f) : 0.f;
        }
        ctx.state["lit"] = lit;
        ctx.state["solved"] = lit == 7;
    }

    void draw(Context& ctx) override {
        const bool solved = ctx.state.at("solved");
        ctx.ui.rect({452, 48, 376, 84}, hex("#142437", .86f), 42);
        ctx.ui.text(solved ? "灯火已亮" : "点亮三盏灯", {640, 67}, 34, hex("#ffeac1"), Align::Center);
        ctx.ui.rect({336, 604, 608, 64}, hex("#142437", .86f), 32);
        ctx.ui.text("按 1   2   3 或点击灯球     R 重置", {640, 620}, 25, Color(1), Align::Center);
    }
};
} // namespace

std::unique_ptr<Game> createGame() { return std::make_unique<Lamps>(); }
} // namespace ifscape
