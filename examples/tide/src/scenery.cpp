#include "tide.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace tide {
namespace {
constexpr float tau = 6.283185307f;

Entity& requireSprite(World& world,const std::string& name,bool collider=false) {
    auto& actor = world.get(name);
    if (!actor.sprite || (collider && !actor.body2d)) {
        throw std::runtime_error(name+" requires sprite"+(collider ? " and body2d" : ""));
    }
    return actor;
}
} // namespace

void Journey::bindWorld(Context& c) {
    auto& world = c.world;
    player = &world.get("player");
    if (!player->body2d) throw std::runtime_error("player requires body2d");
    origin = player->position;
    ray = &requireSprite(world,"ray");

    for (const auto& [id,entity] : world.entities()) {
        if (!entity.properties.contains("kind")) continue;
        auto& actor = requireSprite(world,id);
        actor.visible = false;
        actors.push_back(&actor);
        const auto& properties = actor.properties;
        if (properties.at("kind")=="jelly") {
            const auto& travel = properties.at("travel");
            hazards.push_back({&actor,actor.position,{travel.at(0),travel.at(1),0},
                               properties.at("rate"),properties.at("phase")});
        }
    }

    for (const auto& description : world.properties.at("chapters")) {
        Chapter chapter{};
        chapter.name = description.at("name");
        chapter.tint = hex(description.at("tint").get<std::string>());
        const auto gate = description.at("gate").get<std::string>();
        chapter.gate = &requireSprite(world,gate,true);
        chapter.portal = &world.create(gate+"_halo","portal");
        chapter.portal->parent = gate;
        const auto& pearls = description.at("pearls");
        if (pearls.size()!=3) throw std::runtime_error(gate+" requires three pearls");
        for (int i=0; i<3; ++i) {
            auto& pearl = requireSprite(world,pearls.at(i),true);
            auto& sigil = world.create(gate+"_light"+std::to_string(i+1),"sigil");
            sigil.parent = gate;
            const float angle = .45f*float(i-1);
            sigil.position = {145.f*std::sin(angle),-145.f*std::cos(angle),0};
            chapter.lamps[i] = {&pearl,&sigil,*pearl.body2d,pearl.position};
        }
        levels.push_back(std::move(chapter));
    }
    if (levels.empty()) throw std::runtime_error("sea scene requires at least one chapter");

    for (const std::string layer : {"city","ruins","reef"}) {
        world.create(layer+"0",layer);
        world.create(layer+"1",layer);
    }
}

void Journey::scenery(Context& c) {
    auto& world = c.world;
    const float end = levels[level].gate->position.x-313.f;
    const float follow = std::clamp(player->position.x+172.f,640.f,std::max(640.f,end));
    auto& eye = world.camera2d.center;
    eye.x = glm::mix(eye.x,follow,.11f);
    const float left = eye.x-640.f;
    const float t = tideTime;
    const bool menu = phase==Phase::Menu;
    skyTint = glm::mix(skyTint,levels[level].tint,.021f);
    auto& light = world.get("light");
    light.position = {eye.x+23.f*std::sin(t*.31f),360.f+4.f*std::cos(t*.77f),0};
    light.sprite->color = skyTint;

    // Every parallax tile is wider than the viewport. Two copies cover all x.
    auto layer = [&](const std::string& key,float rate,float offset,float alpha,float tint) {
        auto& a = world.get(key+"0");
        auto& b = world.get(key+"1");
        const float width = a.sprite->size.x;
        const float scroll = std::fmod(left*rate+offset,width);
        a.position = {left-scroll,0,0};
        b.position = {a.position.x+width,0,0};
        Color color = glm::mix(Color(1),skyTint,tint);
        color.a = alpha;
        a.sprite->color = b.sprite->color = color;
    };
    layer("city",.22f,48,.58f,.89f);
    layer("ruins",.51f,menu?190.f:0.f,.77f,.72f);
    layer("reef",1.08f,0,1,.38f);
    world.get("school1").position = {left+std::fmod(437.f+t*31.f,1660.f)-166.f,
                                     176.f+41.f*std::sin(t*.47f),0};
    world.get("school2").position = {left+1430.f-std::fmod(340.f+t*44.f,1620.f),
                                     472.f+55.f*std::cos(t*.37f),0};
    if (c.frame%5==0) {
        Particle p;
        p.texture = "assets/world/bubble.png";
        p.position = {left+c.random(4,1280),c.random(238,671),0};
        p.velocity = {c.random(-12,16),c.random(-63,-27),0};
        p.life = c.random(1.2f,4.8f);
        p.size = c.random(6,19);
        p.endSize = p.size*1.3f;
        p.color = hex("#e1fffb",c.random(.23f,.79f));
        c.emit(p);
    }
}

void Journey::dance(Context& c) {
    for (const auto& h : hazards) {
        h.actor->position = h.origin+h.travel*std::sin(h.phase+h.rate*patrolTime);
    }
    auto& chapter = levels[level];
    chapter.portal->rotation.z = std::fmod(tideTime*27.f,360.f);
    for (int i=0; i<3; ++i) {
        const auto& light = chapter.lamps[i];
        if (light.lit) continue;
        light.object->position.y = light.origin.y+7.f*std::sin(2.3f*patrolTime+i*1.76f);
        if (ticks%10==i && std::abs(light.object->position.x-c.world.camera2d.center.x)<715.f) {
            Particle spark;
            spark.texture = "assets/world/star.png";
            spark.position = light.object->position+Vec3(c.random(-26,26),c.random(-7,19),0);
            spark.velocity = {c.random(-12,12),c.random(-87,-31),0};
            spark.color = hex("#ffec94");
            spark.size = c.random(6,14);
            spark.life = c.random(.46f,.94f);
            c.emit(spark);
        }
    }
    auto velocity = player->body2d->velocity;
    const float face = direction.x<-.02f ? -1.f : direction.x>.02f ? 1.f : glm::sign(ray->scale.x);
    const float tilt = std::clamp(velocity.y*.097f,-30.f,30.f)*face;
    ray->rotation.z = glm::mix(ray->rotation.z,tilt,.21f);
    ray->position.y = 2.4f*std::sin(patrolTime*4.5f);
    ray->scale = {face*(dash>0 ? 1.13f : 1.f),dash>0 ? .84f : 1.f,1.f};
    const float fps = dash>0 ? 28.f : glm::length(velocity)>12.f ? 16.f : 10.f;
    // Preserve the current wing pose when the animation rate changes.
    if (fps!=ray->sprite->fps) {
        ray->sprite->time *= ray->sprite->fps/fps;
        ray->sprite->fps = fps;
    }
    ray->sprite->color = grace>0 && (grace/5)%2==1 ? hex("#ffebce",.51f) : Color(1);
}

void Journey::burst(Context& c,Vec3 point,Color tint,int count,float speed) const {
    for (int i=0; i<count; ++i) {
        Particle p;
        const float a = c.random(0,tau);
        p.texture = i%3 ? "assets/world/star.png" : "assets/world/bubble.png";
        p.position = point;
        p.velocity = Vec3(std::cos(a),std::sin(a),0)*c.random(.27f*speed,speed);
        p.acceleration.y = -43.f;
        p.color = tint;
        p.endColor = Color(1,1,.88f,0);
        p.size = c.random(6,27);
        p.spin = c.random(-240,240);
        p.life = c.random(.35f,.94f);
        c.emit(p);
    }
}

void Journey::trail(Context& c) const {
    const Vec2 velocity = player->body2d->velocity;
    if (dash==0 && (ticks%3!=0 || glm::length(velocity)<14.f)) return;
    if (dash>0 && ticks%3==0) {
        Particle streak;
        streak.position = player->position-Vec3(dashDirection*92.f,0);
        streak.texture = "assets/world/streak.png";
        streak.rotation = glm::degrees(std::atan2(dashDirection.y,dashDirection.x));
        streak.size = 174.f;
        streak.endSize = 101.f;
        streak.life = .27f;
        streak.color.a = .86f;
        c.emit(streak);
    }
    for (int j=0; j<(dash>0?3:1); ++j) {
        Particle p;
        const float face = glm::sign(ray->scale.x);
        p.position = player->position+Vec3(-face*c.random(23,77),c.random(-12,12),0);
        p.velocity = Vec3(-velocity*.14f,0);
        p.velocity.y += c.random(-52,13);
        p.acceleration.y = -23.f;
        p.texture = j==1 ? "assets/world/star.png" : "assets/world/bubble.png";
        p.size = dash>0 ? c.random(13,30) : c.random(6,16);
        p.life = dash>0 ? .46f : .64f;
        p.color = dash>0 ? hex("#fff0a2") : hex("#a7ffef");
        c.emit(p);
    }
}
} // namespace tide
