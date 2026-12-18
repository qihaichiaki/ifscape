#pragma once

#include <ifscape/ifscape.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <string>
#include <vector>

namespace vale {
using namespace ifscape;

inline Vec2 ground(Vec3 p) { return {p.x, p.z}; }
inline Vec3 above(Vec2 p, float h) { return {p.x, h, p.y}; }
inline Vec2 rotate(Vec2 p, float a) {
    const float s = std::sin(a), c = std::cos(a);
    return {c*p.x+s*p.y, c*p.y-s*p.x};
}
inline std::string sound(const std::string& name) { return "assets/audio/" + name + ".wav"; }
inline std::string featherId(int n) { return "feather_" + std::to_string(n); }
inline float option(const Context& c, const char* key, float base, float lower, float upper) {
    return std::clamp(c.config.value(key, base), lower, upper);
}

// Draw and input deliberately share these design-space rectangles.
namespace layout {
inline constexpr Rect embark{91, 408, 297, 63}, guide{91, 491, 297, 52};
inline constexpr Rect back{500, 536, 280, 55}, mute{1204, 25, 50, 50};
inline constexpr Rect resume{477, 440, 326, 55}, restart{477, 510, 326, 50};
inline constexpr Rect replay{93, 477, 314, 62}, menu{93, 557, 314, 49};
inline constexpr Rect action{488, 627, 304, 56}, cancel{554, 557, 172, 40};
inline constexpr Rect pause{1144, 25, 50, 50};
inline Rect key(int i) { return {378.f + 185.f*i, 389, 154, 119}; }
}

enum class Phase { Menu, Guide, Roam, Paused, Echo, Won };

struct Note {
    std::string id, title;
    Color accent{1};
    Vec2 center{0};
    bool lit = false;
    float pulse = 0;
};
struct Island {
    Vec2 center;
    float radius;
};
struct Bridge {
    Vec2 center, halfSize;
};
struct Canopy {
    Vec2 center;
    float radius;
    bool low;
};

class Vale final : public Game {
    Phase phase = Phase::Menu;
    Camera3D titleCamera;
    Vec3 spawn{0}, lastSafe{0};
    Vec2 gate{0};
    std::vector<Island> islands;
    std::vector<Bridge> bridges;
    std::vector<Canopy> trees;
    std::array<Note, 3> notes;
    std::vector<int> order;
    std::vector<std::string> balloons;
    int featherCount = 0, birdCount = 0;
    int feathers = 0, rescues = 0, matched = 0, inReach = -1, foot = 0, mistakes = 0;
    bool byGate = false, onBridge = false, muted = false, gliding = false, spent = false;
    bool hudVisible = true;
    float wind = 1, yaw = 0, pitch = 0, zoom = 0, viewRadius = 0, sails = 0;
    float fall = 0, bob = 0, animTime = 0, footTimer = 0, playTime = 0, fanfare = 0;
    float bestTime = 0, noticeTime = 0, poseTime = 0, mistakeTime = 0;
    std::string notice;

    void start(Context&) override;
    void update(Context&, float) override;
    void afterPhysics(Context&, float) override;
    void draw(Context&) override;
    void stop(Context& c) override { c.audio.stopMusic(); }

    void begin(Context&);
    void publish(Context&) const;
    void setVolume(Context&) const;
    void message(std::string, float duration = 2.3f);
    void interact(Context&);
    void playNote(Context&, int index, bool spatial);
    void echo(Context&, int key);
    void win(Context&);

    void move(Context&, float);
    bool surface(Vec2 position, float margin = 0) const;
    void checkRoute(Context&, float);
    void follow(Context&, float);
    void dress(Context&, float);
    void animate(Context&, float);
    void burst(Context&, Vec3 position, Color color, int count, float strength = 1);
    void ambient(Context&);
    void hud(Context&) const;
    void title(Context&) const;
    void guide(Context&) const;
    void finale(Context&) const;
    void minimap(Context&) const;
    void waypoints(Context&) const;
};
} // namespace vale
