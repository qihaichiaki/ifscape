#pragma once
#include <ifscape/ifscape.hpp>
#include <array>

namespace tide {
using namespace ifscape;

// Bounds are shared by the interaction and painting passes.
inline constexpr Rect playButton{176,388,312,76};
inline constexpr Rect actionButton{495,389,290,70};
inline constexpr Rect menuButton{523,468,234,37};
inline constexpr Rect pauseButton{1149,19,49,49};
inline constexpr Rect soundButton{1210,19,49,49};
inline constexpr Rect dashButton{1134,625,123,64};

enum class Phase { Menu, Playing, Paused, Won, Lost };

struct Lamp {
    Entity* object;
    Entity* sigil;
    Body2D body;
    Vec3 origin;
    bool lit = false;
};

struct Chapter {
    std::string name;
    Entity* gate;
    Entity* portal;
    std::array<Lamp,3> lamps;
    Color tint;
};

struct Patrol {
    Entity* actor;
    Vec3 origin, travel;
    float rate, phase;
};

class Journey final : public Game {
public:
    void start(Context&) override;
    void update(Context&,float) override;
    void afterPhysics(Context&,float) override;
    void draw(Context&) override;
    void stop(Context&) override;

private:
    Phase phase = Phase::Menu;
    std::vector<Chapter> levels;
    std::vector<Patrol> hazards;
    std::vector<Entity*> actors;
    Entity *player{}, *ray{};
    Vec3 origin{};
    Vec2 direction{1,0}, dashDirection{1,0};
    Color skyTint{1};
    float tideTime = 0.f, patrolTime = 0.f;
    int level = 0, lights = 0, hearts = 3, ticks = 0;
    int dash = 0, cooldown = 0, grace = 0, knockback = 0;
    int travelFlash = 0, hintTime = 0, nextHint = 0, hits = 0;
    int best = 0, retries = 0;
    bool muted = false, skipPointer = false, newRecord = false, showHud = true;
    std::string hint;

    void bindWorld(Context&);
    void begin(Context&,bool retry);
    void enter(Context&,int index,bool throughGate);
    void move(Context&);
    void resolve(Context&);
    void damage(Context&,const Entity&);
    void collect(Context&,Lamp&);
    void finish(Context&);
    void announce(std::string,int frames=145);
    Entity& target() const;
    void publish(Context&) const;

    void scenery(Context&);
    void dance(Context&);
    void burst(Context&,Vec3,Color,int,float) const;
    void trail(Context&) const;
    void menu(Context&) const;
    void hud(Context&) const;
    void dialog(Context&) const;
};
} // namespace tide
