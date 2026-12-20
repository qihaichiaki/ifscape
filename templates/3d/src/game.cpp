#include <ifscape/ifscape.hpp>
#include <ifscape/motion3d.hpp>
#include <cmath>

namespace ifscape {
namespace {
class Lamps final : public Game {
    // A unit sphere has diameter one. Of the visible lamp targets, select
    // the closest along the ray, even when two overlap in screen space.
    static int lampAt(const Context& ctx, Vec2 point) {
        const auto ray = pointerRay3D(ctx, point);
        if (!ray)
            return 0;
        float nearest = ray->distance;
        int target = 0;
        for (int i = 1; i <= 3; ++i) {
            const auto& lamp = ctx.world.get("lamp" + std::to_string(i));
            if (!lamp.visible)
                continue;
            const auto hit = ray->hitSphere(lamp.position, .5f * lamp.scale.x);
            if (hit && *hit < nearest) {
                nearest = *hit;
                target = i;
            }
        }
        return target;
    }

    void start(Context& ctx) override { ctx.state = {{"lit", 0}, {"solved", false}, {"hover", 0}}; }

    void update(Context& ctx, float) override {
        if (ctx.input.pressed("R")) ctx.reset();
        int lit = ctx.state.at("lit");
        for (const auto& press : ctx.input.mousePresses()) {
            if (press.button != "LEFT")
                continue;
            const int target = lampAt(ctx, press.position);
            if (target)
                lit ^= 1 << (target - 1);
        }
        const int hover = lampAt(ctx, ctx.input.mouse);
        for (int i = 0; i < 3; ++i) {
            const auto key = std::to_string(i + 1);
            auto& lamp = ctx.world.get("lamp" + key);
            lamp.position.y = 1.7f + .1f * std::sin(2.f * float(ctx.time) + i);
            if (ctx.input.pressed(key))
                lit ^= 1 << i;
            const bool on = (lit & (1 << i)) != 0;
            const bool pointed = hover == i + 1;
            lamp.mesh->color = hex(on ? (pointed ? "#fff4c4" : "#ffce75") : (pointed ? "#7bc8e8" : "#35536c"));
            lamp.mesh->emissive = on ? ctx.config.value("glow", .9f) : 0.f;
            if (lamp.light)
                lamp.light->intensity = on ? 5.f : 0.f;
        }
        ctx.state["lit"] = lit;
        ctx.state["hover"] = hover;
        ctx.state["solved"] = lit == 7;
    }

    void draw(Context& ctx) override {
        const bool solved = ctx.state.at("solved");
        const Rect title = ctx.screen().anchor({.5f, 0}, {376, 84}, {0, 48});
        const Rect footer = ctx.screen().anchor({.5f, 1}, {608, 64}, {0, -52});
        ctx.ui.rect(title, hex("#142437", .86f), 42);
        ctx.ui.text(solved ? "灯火已亮" : "点亮三盏灯", title.at({.5f, 0}) + Vec2(0, 19), 34, hex("#ffeac1"), Align::Center);
        ctx.ui.rect(footer, hex("#142437", .86f), 32);
        ctx.ui.text("按 1   2   3 或点击灯球     R 重置", footer.at({.5f, .25f}), 25, Color(1), Align::Center);
    }
};
} // namespace

std::unique_ptr<Game> createGame() { return std::make_unique<Lamps>(); }
} // namespace ifscape
