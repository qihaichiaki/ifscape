#include "tide.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace tide {
namespace {
void effect(Context& c, const std::string& file, float gain = .62f) {
    c.audio.play("assets/sound/" + file + ".wav",gain);
}

float speed(const Context& c,const char* key,float fallback) {
    return std::clamp(c.config.value(key,fallback),10.f,1200.f);
}
} // namespace

void Journey::start(Context& c) {
    bindWorld(c);
    scenery(c);
    const Json record = c.load("best",0);
    best = record.is_number_integer() ? std::max(0,record.get<int>()) : 0;
    const Json preference = c.load("muted",false);
    muted = preference.is_boolean() && preference.get<bool>();
    c.audio.volume(muted ? 0.f : c.config.value("masterVolume",.82f));
    c.audio.music("assets/sound/ocean.wav",c.config.value("musicVolume",.48f));
    publish(c);
}

void Journey::stop(Context& c) { c.audio.stopMusic(); }

void Journey::announce(std::string message,int frames) {
    hint = std::move(message);
    hintTime = frames;
}

void Journey::begin(Context& c,bool retry) {
    if (!retry) {
        ticks = hits = retries = 0;
        patrolTime = 0;
        level = 0;
    } else {
        ++retries;
    }
    hearts = 3;
    phase = Phase::Playing;
    showHud = true;
    c.frozen = false;
    c.particles.clear();
    skipPointer = c.input.mouseHeld();
    newRecord = false;
    for (auto* actor : actors) actor->visible = true;
    for (int i=0; i<int(levels.size()); ++i) {
        auto& chapter = levels[i];
        chapter.portal->visible = i<level;
        for (auto& lamp : chapter.lamps) {
            lamp.lit = i<level;
            lamp.object->visible = !lamp.lit;
            lamp.object->properties["lit"] = lamp.lit;
            if (lamp.lit) lamp.object->body2d.reset();
            else lamp.object->body2d = lamp.body;
            lamp.sigil->visible = lamp.lit;
        }
    }
    enter(c,level,false);
    effect(c,"begin");
    c.post("journey.started",{{"chapter",level+1},{"retries",retries}});
}

void Journey::enter(Context& c,int index,bool throughGate) {
    level = index;
    const bool recover = throughGate && hearts<3;
    lights = dash = cooldown = grace = knockback = nextHint = 0;
    direction = {1,0};
    auto& chapter = levels[level];
    auto& left = c.world.get("left");
    auto& right = c.world.get("right");
    left.position.x = level ? levels[level-1].gate->position.x+28.f : -45.f;
    right.position.x = chapter.gate->position.x+175.f;
    player->position = level ? Vec3{left.position.x+200.f,360,0} : origin;
    player->body2d->velocity = {0,0};
    ray->scale.x = 1;
    ray->rotation.z = 0;
    ray->sprite->color = Color(1);
    if (!throughGate) {
        c.world.camera2d.center.x = std::max(640.f,player->position.x+180.f);
        skyTint = chapter.tint;
        travelFlash = 0;
    } else {
        travelFlash = 34;
        grace = 50;
        hearts = std::min(3,hearts+1);
        burst(c,player->position,hex("#76ffdf"),28,140);
    }
    if (level==0) announce("收齐三颗汐光珠，穿过海月门",240);
    else if (recover) announce(chapter.name+"   ·   汐光补充了生命",128);
    else announce(chapter.name+"   ·   收集下一组汐光珠",128);
    c.post("chapter.enter",{{"chapter",level+1},{"name",chapter.name}});
}

void Journey::update(Context& c,float delta) {
    const auto& keys = c.input;
    const bool confirm = keys.pressed("ENTER");
    if (!keys.mouseHeld()) skipPointer = false;
    if (phase==Phase::Playing && keys.pressed("TAB")) showHud=!showHud;
    if (keys.pressed("M") || ((showHud || phase!=Phase::Playing) && c.clicked(soundButton))) {
        muted = !muted;
        skipPointer = keys.mouseHeld();
        c.audio.volume(muted ? 0.f : c.config.value("masterVolume",.82f));
        c.save("muted",muted);
        if (!muted) effect(c,"tap",.4f);
    }
    if (phase==Phase::Menu) {
        if (confirm || keys.pressed("SPACE") || c.clicked(playButton)) begin(c,false);
    } else if (phase==Phase::Playing) {
        if (keys.pressed("ESCAPE") || keys.pressed("P") || (showHud && c.clicked(pauseButton))) {
            phase = Phase::Paused;
            c.frozen = true;
            effect(c,"tap",.4f);
        } else if (keys.pressed("R")) begin(c,false);
    } else if (keys.pressed("R")) {
        begin(c,false);
    } else if (c.clicked(menuButton) || (keys.pressed("ESCAPE") && phase!=Phase::Paused)) {
        c.reset();
        return;
    } else if (confirm || c.clicked(actionButton) ||
               (phase==Phase::Paused && (keys.pressed("ESCAPE") || keys.pressed("P")))) {
        if (phase==Phase::Paused) {
            phase = Phase::Playing;
            c.frozen = false;
            skipPointer = keys.mouseHeld();
            effect(c,"tap",.4f);
        } else begin(c,phase==Phase::Lost);
    }
    if (c.frozen) return;
    tideTime += delta;
    if (phase==Phase::Playing) {
        ++ticks;
        patrolTime += delta*std::clamp(c.config.value("jellyRate",1.f),0.f,4.f);
        for (int* clock : {&dash,&cooldown,&grace,&knockback,&travelFlash,&hintTime,&nextHint}) {
            if (*clock>0) --*clock;
        }
        move(c);
        dance(c);
    }
}

void Journey::move(Context& c) {
    const auto& k = c.input;
    auto& velocity = player->body2d->velocity;
    Vec2 wish{int(k.held("D")||k.held("RIGHT"))-int(k.held("A")||k.held("LEFT")),
              int(k.held("S")||k.held("DOWN"))-int(k.held("W")||k.held("UP"))};
    const bool dashClicked=showHud && c.clicked(dashButton);
    if (dashClicked) skipPointer = true;
    if (wish==Vec2(0) && !skipPointer && k.mouseHeld()) {
        wish = c.screenToWorld(k.mouse)-Vec2(player->position);
        if (glm::length(wish)<8.f) wish = Vec2(0);
    }
    if (glm::length(wish)>0.f) wish = glm::normalize(wish);
    if (knockback>0) return;
    if (dash==0 && wish!=Vec2(0)) direction = wish;
    if (ticks>1 && dash==0 && cooldown==0 &&
        (k.pressed("SPACE") || k.pressed("SHIFT") || k.mousePressed("RIGHT") || dashClicked)) {
        dash = std::clamp(c.config.value("dashFrames",15),1,90);
        cooldown = std::clamp(c.config.value("dashCooldown",72),dash,600);
        dashDirection = direction;
        effect(c,"dash",.46f);
        burst(c,player->position,hex("#87ffde"),12,121);
        c.post("ray.dash");
    }
    if (dash>0) velocity = dashDirection*speed(c,"dashSpeed",764.f);
    else {
        const float swim = speed(c,"speed",282.f);
        // Brake briskly on release, so the player can park next to columns.
        velocity = glm::mix(velocity,wish*swim,wish==Vec2(0) ? .29f : .23f);
        if (glm::length(velocity)<.05f) velocity = Vec2(0);
    }
}

void Journey::collect(Context& c,Lamp& lamp) {
    lamp.lit = lamp.sigil->visible = true;
    lamp.object->visible = false;
    lamp.object->body2d.reset();
    lamp.object->properties["lit"] = true;
    ++lights;
    effect(c,"chime"+std::to_string(lights),.68f);
    burst(c,lamp.object->position,hex("#ffdf7e"),25,158);
    c.post("pearl.collected",{{"id",lamp.object->id},{"chapter",level+1},{"count",lights}});
    if (lights==3) {
        levels[level].portal->visible = true;
        announce("海月门已开启   ·   游入光环",154);
        effect(c,"awaken",.53f);
    } else if (level==0 && lights==1) {
        announce("小心粉色水母   ·   空格冲刺可穿过它",200);
    }
}

void Journey::damage(Context& c,const Entity& jelly) {
    --hearts;
    ++hits;
    grace = std::clamp(c.config.value("hurtGrace",108),20,360);
    knockback = 10;
    Vec2 push = player->position-jelly.position;
    push = glm::length(push)>1 ? glm::normalize(push) : -direction;
    player->body2d->velocity = push*301.f;
    effect(c,"hurt",.48f);
    burst(c,player->position,hex("#ff9578"),20,157);
    c.post("ray.hit",{{"source",jelly.id},{"hearts",hearts}});
    if (hearts==0) {
        phase = Phase::Lost;
        hintTime = 0;
        c.frozen = true;
        effect(c,"drift",.61f);
    } else announce("短暂无敌   ·   等待水母游开或用空格冲刺",133);
}

void Journey::resolve(Context& c) {
    auto& chapter = levels[level];
    for (auto& lamp : chapter.lamps) {
        if (!lamp.lit && c.touching("player",lamp.object->id)) collect(c,lamp);
    }
    if (dash==0 && grace==0) {
        for (const auto& jelly : hazards) {
            if (c.touching("player",jelly.actor->id)) {
                damage(c,*jelly.actor);
                break;
            }
        }
    }
    if (phase!=Phase::Playing || !c.touching("player",chapter.gate->id)) return;
    if (lights!=3) {
        if (nextHint==0) {
            announce("海月门还缺 "+std::to_string(3-lights)+" 颗汐光珠   ·   跟随金色指引",149);
            nextHint = 180;
        }
        return;
    }
    if (level+1==int(levels.size())) finish(c);
    else {
        burst(c,chapter.gate->position,hex("#fffab5"),52,241);
        effect(c,"awaken",.66f);
        enter(c,level+1,true);
    }
}

void Journey::finish(Context& c) {
    phase = Phase::Won;
    hintTime = 0;
    c.frozen = true;
    newRecord = best==0 || ticks<best;
    if (newRecord) {
        best = ticks;
        c.save("best",best);
    }
    effect(c,"finish",.78f);
    c.post("journey.finished",{{"ticks",ticks},{"record",newRecord},{"hits",hits}});
}

void Journey::afterPhysics(Context& c,float) {
    if (phase==Phase::Playing) {
        resolve(c);
        if (phase==Phase::Playing) trail(c);
    }
    if (!c.frozen) scenery(c);
    publish(c);
}

Entity& Journey::target() const {
    const auto& chapter = levels[level];
    for (const auto& lamp : chapter.lamps) {
        if (!lamp.lit) return *lamp.object;
    }
    return *chapter.gate;
}

void Journey::publish(Context& c) const {
    constexpr auto phases = std::array{"menu","playing","paused","won","lost"};
    c.state.update({
        {"phase",phases[int(phase)]},{"chapter",level+1},{"chapterName",levels[level].name},
        {"pearls",level*3+lights},{"chapterPearls",lights},{"total",levels.size()*3},
        {"gateOpen",lights==3},{"target",target().id},{"hearts",hearts},{"hits",hits},
        {"elapsed",ticks/60.0},{"ticks",ticks},{"bestTicks",best},{"newRecord",newRecord},
        {"retries",retries},{"muted",muted},{"hud",showHud},{"dashFrames",dash},{"cooldownFrames",cooldown},
        {"shieldFrames",grace},{"hint",hintTime>0?hint:""}
    });
}
} // namespace tide

std::unique_ptr<ifscape::Game> ifscape::createGame() {
    return std::make_unique<tide::Journey>();
}
