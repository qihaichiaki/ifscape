#include <ifscape/ifscape.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <string>

namespace ifscape {
namespace {
constexpr Rect primary{708, 638, 116, 46};
constexpr Rect undo{836, 638, 96, 46};
constexpr Rect reset{944, 638, 96, 46};
constexpr Rect sound{1194, 26, 60, 60};
constexpr Rect crystal{599, 278, 82, 95};
constexpr auto ink = "#113748";
constexpr auto cream = "#fff4d6";
constexpr auto gold = "#ffcf78";
constexpr auto center = Align::Center;
constexpr const char* petals[] = {"#ff9cab", "#ffdb79", "#ff926c", "#eea5e0", "#fff184"};
constexpr const char* tides[] = {"第一潮  ·  初晴", "第二潮  ·  镜海", "第三潮  ·  满月"};

std::string id(int i) { return "lotus" + std::to_string(i + 1); }

float smooth(float t) { return t*t*(3.f-2.f*t); }

// Integer phase avoids accumulating drift during a long play session.
float wave(uint64_t tick, int period) {
    const float x = float(tick % period) / float(period);
    return 1.f - 2.f * smooth(std::abs(2.f*x-1.f));
}

Vec2 anchor(Context& c, int i) {
    const auto& pool = c.world.get("pool" + std::to_string(i + 1));
    return Vec2(c.project(pool.position + Vec3(0, .69f, 0)));
}

Rect target(Context& c, int i) {
    const Vec2 p = anchor(c, i);
    return {p.x - 84, p.y - 77, 168, 158};
}

void spark(Context& c, Vec3 position, float size, Color color, float life) {
    Particle p;
    p.in3D = true;
    p.position = position;
    p.size = size;
    p.color = color;
    p.life = life;
    p.texture = "assets/ui/shine.png";
    p.spin = 72;
    c.emit(p);
}

void shower(Context& c, Vec3 origin, bool opened, int count, float speed) {
    for (int i = 0; i < count; ++i) {
        const float angle = c.random(0, 6.2831853f);
        const float radius = speed * c.random(.31f, 1.23f);
        Particle p;
        p.in3D = true;
        p.position = origin + Vec3(0, .3f, 0);
        p.velocity = {std::cos(angle)*radius, speed*c.random(1.35f, 2.55f), std::sin(angle)*radius};
        p.acceleration = {0, -3.2f, 0};
        p.color = hex(opened ? (i%3 ? "#ffea91" : "#fff8dc") : "#8cfff3");
        p.endColor = hex(opened ? "#ff8961" : "#39cde5", 0);
        p.size = c.random(.08f, .218f);
        p.spin = c.random(-200, 200);
        p.rotation = c.random(0, 300);
        p.life = c.random(.48f, 1.1f);
        p.texture = i % 3 ? "assets/ui/shine.png" : "assets/ui/fall.png";
        c.emit(p);
    }
}

void pill(UI& ui, Rect r) {
    const float radius = r.h*.5f;
    ui.rect({r.x, r.y+5, r.w, r.h}, hex("#163247", .22f), radius);
    ui.rect(r, hex("#e2f1d3", .62f), radius);
    ui.rect(r.inset(1.4f, 1.4f), hex(ink, .965f), radius);
}

void control(Context& c, Rect r, const std::string& key, const std::string& title, bool bright, bool enabled) {
    const bool over = enabled && r.contains(c.input.mouse);
    auto& ui = c.ui;
    const Color bg = bright ? hex(over ? cream : gold) : hex(over ? "#446171" : "#294c5c");
    const Color label = bright ? hex(ink) : hex(cream, enabled ? 1.f : .42f);
    ui.rect(r, bg, 23);
    if (key.empty()) {
        ui.text(title, r.at({.5f, 0}) + Vec2(0, 12), 19, label, center);
    } else {
        const float left = r.x + (r.w - 76)*.5f;
        ui.rect({left, r.y+9, 28, 28}, bright ? hex(ink) : hex("#12394d"), 8);
        ui.text(key, {left+14, r.y+13}, 17, hex(cream, enabled ? 1.f : .42f), center);
        ui.text(title, {left+56, r.y+13}, 17, label, center);
    }
}

class Garden final : public Game {
    std::array<float, 5> growth{};

    void paint(Context& c, int i, bool open, bool focus) const {
        auto& bloom = c.world.get(id(i));
        auto& pearl = c.world.get("pearl" + std::to_string(i+1));
        const float t = smooth(growth[i]);
        const float bob = wave(c.frame + 37*i, 224);
        bloom.mesh->time = t;
        bloom.mesh->color = glm::mix(hex("#a7b4ff"), hex(petals[i]), t);
        bloom.mesh->emissive = (focus ? .126f : 0.f) + .074f - .026f*t;
        bloom.rotation = {8.f + 2.2f*bob, i*26.f + bob*3.f, 0};
        bloom.position.y = 1.015f + .113f*t + .027f*bob;
        bloom.scale = Vec3(1.f + (focus ? .045f : 0.f) + .061f*t*(1-t)*4);
        pearl.mesh->color = hex(open ? "#ffce52" : "#276973");
        pearl.mesh->emissive = open ? .67f : .03f;
    }

    void start(Context& c) override {
        c.state = {{"command",0}, {"hover",0}, {"muted",false}};
        c.audio.volume(c.config.value("volume", .72f));
        c.audio.music("assets/audio/shore.wav", .235f);
        // The Lua start hook runs immediately after this one. Match its frame-zero pose.
        const int opening = c.config.value("opening", 5);
        for (int i = 0; i < 5; ++i) {
            const bool open = (opening & (1 << i)) != 0;
            growth[i] = open ? 1.f : 0.f;
            paint(c, i, open, false);
        }
    }

    void update(Context& c, float) override {
        const auto& input = c.input;
        auto& s = c.state;
        if (input.pressed("M") || c.clicked(sound)) s["muted"] = !s.at("muted").get<bool>();
        c.audio.volume(s.at("muted").get<bool>() ? 0.f : std::clamp(c.config.value("volume", .72f), 0.f, 1.f));
        const bool won = s.at("phase") == "won";
        int command = 0, hover = 0;
        for (int i = 0; i < 5; ++i) {
            const auto hit = target(c, i);
            if (hit.contains(input.mouse)) hover = i+1;
            if (!won && !command && (input.pressed(std::to_string(i+1)) || c.clicked(hit))) command = i+1;
        }
        if (won && (c.clicked(primary) || input.pressed("ENTER"))) command = -3;
        if (!won && (c.clicked(primary) || c.clicked(crystal) || input.pressed("H"))) command = -2;
        if (c.clicked(undo) || input.pressed("Z")) command = -1;
        if (c.clicked(reset) || input.pressed("R")) {
            c.reset();
            command = 0;
        }
        s["hover"] = hover;
        s["command"] = command;
    }

    void afterPhysics(Context& c, float) override {
        const auto& s = c.state;
        const bool won = s.at("phase") == "won";
        const int board = s.at("board");
        const int source = s.at("last");
        const int pulse = s.at("lastPulse");
        const int hint = s.at("hint");
        const auto age = c.frame - s.at("turnAt").get<uint64_t>();
        const float step = 1.f / std::clamp(c.config.value("flowerFrames", 22), 2, 150);
        if (!age) {
            if (source > 0) {
                const auto& plant = c.world.get(id(source-1));
                c.audio.play("assets/audio/" + std::to_string(source) + ".wav", .59f, plant.position.x*.14f);
            } else {
                c.audio.play("assets/audio/undo.wav", .48f);
            }
            if (won) c.audio.play("assets/audio/swell.wav", .69f);
        }
        if (s.at("command") == -2 && hint > 0) c.audio.play("assets/audio/" + std::to_string(hint) + ".wav", .38f);

        for (int i = 0; i < 5; ++i) {
            const bool open = (board & (1 << i)) != 0;
            growth[i] = std::clamp(growth[i] + (open ? step : -step), 0.f, 1.f);
            paint(c, i, open, !won && (hint == i+1 || s.at("hover") == i+1));
            const auto& plant = c.world.get(id(i));
            if (!age && ((pulse & (1 << i)) || won)) shower(c, plant.position, open, won ? 17 : 10, 1.f);
            if (open && (c.frame + 7*i) % 51 == 0) {
                const auto x = c.random(-.53f,.53f);
                spark(c, plant.position + Vec3(x,.45f,.1f), .157f, hex(cream), .59f);
            }
            if (age < 21 && source > 0 && source != i+1 && (pulse & (1 << i))) {
                const Vec3 start = c.world.get(id(source-1)).position;
                const float t = float(age)/20.f;
                Vec3 stream = glm::mix(start, plant.position, t) * (1.f + t*(1.f-t)*.902f);
                stream.y = 1.42f - 2.f*t*(1.f-t);
                spark(c, stream, .24f, hex("#befef5"), .27f);
            }
        }

        auto& beacon = c.world.get("beacon");
        beacon.position.y = 1.71f + .082f*wave(c.frame, 159) + (won ? .164f : 0.f);
        beacon.rotation.y = float(c.frame % 480)*.75f;
        beacon.mesh->color = hex(won ? "#ffcf73" : "#ffffff");
        beacon.mesh->emissive = won ? .42f : .055f;
        c.world.get("sails").rotation.z = 28.f + float(c.frame % 1440)*.25f;
        auto& boat = c.world.get("boat");
        boat.rotation = {1.9f*wave(c.frame+41, 209), 18.f+3*wave(c.frame, 342), 3.2f*wave(c.frame, 167)};
        boat.position.y = -.477f+.039f*wave(c.frame, 154);
        if (won && age < 104 && age % 12 == 0) shower(c, beacon.position, true, 8, 1.66f);
        if (c.frame % 9 == 0) {
            const float x = c.random(6.22f,9.42f) * (c.frame % 2 ? 1.f : -1.f);
            const float z = c.random(-7.4f,5.7f);
            spark(c, {x,-.44f,z}, .24f, hex("#e2fff1",.89f), 1.24f);
        }
    }

    static void title(UI& ui, bool won) {
        const std::string text = won ? "满 岛 花 开" : "潮 汐 花 园";
        ui.text(text, {640,20}, 36, hex("#103950", .69f), center);
        ui.text(text, {640,17}, 36, hex(cream), center);
        ui.text("T I D A L    G A R D E N", {640,62}, 14, hex("#ffeab6"), center);
        ui.image("assets/ui/branch.png", {468,24,74,30}, hex(gold));
        ui.image("assets/ui/branch.png", {738,24,74,30}, hex(gold), 0, {1,0,-1,1});
    }

    static void stats(Context& c) {
        auto& ui = c.ui;
        const auto& s = c.state;
        const bool muted = s.at("muted");
        pill(ui, {970,26,208,60});
        ui.image("assets/ui/bloom.png", {984,37,38,38});
        ui.text(std::to_string(s.at("opened").get<int>()) + " / 5", {1057,42}, 24, hex(cream), center);
        ui.rect({1094,44,1.4f,24}, hex(cream,.34f));
        ui.text(std::to_string(s.at("moves").get<int>()) + " 步", {1134,45}, 18, hex(cream), center);
        pill(ui, sound);
        if (sound.contains(c.input.mouse)) ui.rect(sound.inset(3,3), hex("#376773"), 27);
        ui.image("assets/ui/music.png", {1207,39,34,34}, hex(cream, muted ? .44f : 1.f));
        if (muted) {
            for (int i = 0; i <= 28; ++i)
                ui.rect({1208.f+i, 68.f-i, 3, 3}, hex(gold), 1.5f);
        }
    }

    static void badges(Context& c, bool won) {
        auto& ui = c.ui;
        const auto& s = c.state;
        const int hint = s.at("hint");
        const int hover = s.at("hover");
        const int first = hint > 0 ? hint : hover;
        const int affected = first ? s.at("entities").at(id(first-1)).at("pulse").get<int>() : 0;
        for (int i = 0; i < 5; ++i) {
            const auto& flower = s.at("entities").at(id(i));
            const bool open = flower.at("open");
            const bool focus = first == i+1 && !won;
            const bool linked = (affected & (1 << i)) && !won;
            const Vec2 p = anchor(c, i);
            const float x = p.x;
            const float y = p.y + 63.f;
            if (linked) {
                const float alpha = focus ? .93f : .42f;
                ui.image("assets/ui/halo.png", {x-96, p.y-54, 192, 144}, hex(focus ? gold : cream, alpha));
            }
            if (focus) {
                const float offset = 4.f*wave(c.frame, 76);
                ui.image("assets/ui/shine.png", {x-15, p.y-91+offset, 30, 30}, hex("#fff5ac"));
            }
            ui.rect({x-18,y-15,36,36}, hex("#0b3949",.39f), 18);
            ui.rect({x-18,y-18,36,36}, hex(focus ? "#fffcd2" : open ? "#a55a34" : "#dde8cd"), 18);
            ui.rect({x-16,y-16,32,32}, hex(focus ? "#ffb639" : open ? gold : ink), 16);
            ui.text(std::to_string(i+1), {x,y-12}, 21, hex(focus || open ? ink : cream), center);
        }
    }

    static void instructions(Context& c, bool won) {
        auto& ui = c.ui;
        const auto& s = c.state;
        const int tide = s.at("tide"), hint = s.at("hint");
        const bool gap = (s.at("entities").at("lotus1").at("pulse").get<int>() & 16) == 0;
        const bool history = !s.at("history").get_ref<const std::string&>().empty();
        std::string heading = std::string(tides[tide-1]) + "     让五朵莲花同时盛开";
        std::string guide = "点花或按 1 到 5，左右相邻的花也会一起开合";
        if (gap) guide = "点花会带动相邻的花，唯独 1 号不会带动 5 号";
        if (hint > 0) heading = std::string(tides[tide-1]) + "     提示：试试第 " + std::to_string(hint) + " 朵花";
        if (hint < 0) heading = "水路暂时不通，试试撤销或重来";
        if (won) {
            heading = std::string(tides[tide-1]) + "     " + std::to_string(s.at("moves").get<int>()) + " 步满开";
            guide = tide == 3 ? "三潮已过，海岛又迎来一季花期" : "潮泉亮了！按回车或点右侧按钮迎接下一潮";
        }
        pill(ui, {220,626,840,70});
        ui.text(heading, {249,636}, 19, hex(gold));
        ui.text(guide, {249,665}, 17, hex(cream));
        control(c, primary, won ? "" : "H", won ? (tide == 3 ? "再游一轮" : "下一潮") : "提示", true, true);
        control(c, undo, "Z", "撤销", false, history);
        control(c, reset, "R", "重来", false, true);
    }

    void draw(Context& c) override {
        const bool won = c.state.at("phase") == "won";
        title(c.ui, won);
        stats(c);
        badges(c, won);
        instructions(c, won);
    }
};
} // namespace

std::unique_ptr<Game> createGame() { return std::make_unique<Garden>(); }
} // namespace ifscape
