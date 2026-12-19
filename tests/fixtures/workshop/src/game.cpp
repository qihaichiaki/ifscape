#include <ifscape/ifscape.hpp>

namespace ifscape {
class Counter final : public Game {
    Rect box(Context& c) const { return c.screen().anchor({.5f, 1}, {300, 64}, {0, -54}); }
    void start(Context& c) override { c.state["count"] = 0; }
    void update(Context& c, float) override {
        if (c.input.pressed("SPACE") || c.clicked(box(c))) {
            int next = c.state.at("count").get<int>() + 1;
            c.state["count"] = next;
            c.post("counted", next);
        }
        if (c.input.pressed("R"))
            c.reset();
    }
    void draw(Context& c) override {
        const Rect button = box(c);
        c.ui.button(button, "点击或按空格  " + std::to_string(c.state.at("count").get<int>()), 24,
                    button.contains(c.input.mouse), hex("#17616b"));
    }
};
std::unique_ptr<Game> createGame() {
    return std::make_unique<Counter>();
}
} // namespace ifscape
