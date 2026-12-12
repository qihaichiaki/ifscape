#include "vale.hpp"

namespace vale {
namespace {
constexpr float tau = 6.283185307f;
const std::string star = "assets/ui/star.png";
const std::string leaf = "assets/ui/leaf.png";
}

void Vale::animate(Context& c, float delta) {
    auto& w = c.world;
    for (int i = 0; i < featherCount; ++i) {
        auto& e = w.get(featherId(i));
        if (!e.visible) continue;
        e.position.y = .921f+.13f*std::sin(2.93f*animTime+.654f*i);
        e.rotation.y = std::fmod(animTime*82+i*53,360.f);
    }
    for (auto& n : notes) {
        n.pulse = std::max(0.f,n.pulse-delta);
        const float arrival = (1.4f-n.pulse)*17;
        auto& body = w.get(n.id+"_bell");
        body.rotation.z = 1.8f*std::sin(animTime*1.36f+n.center.x)
                         + 18.f*n.pulse*std::sin(arrival);
        body.mesh->emissive = .095f*n.pulse+(n.lit ? .038f : 0);
        auto& wheel = w.get(n.id+"_vanes");
        const float rate = n.lit ? 86 : 12;
        wheel.rotation.z = std::fmod(wheel.rotation.z+delta*(rate+n.pulse*112),360.f);
        auto& shine = w.get(n.id+"_halo");
        shine.position.y = .22f+.082f*std::sin(animTime*2.45f);
        shine.rotation.y = std::fmod(animTime*43,360.f);
    }
    w.get("gate_halo").rotation.y = std::fmod(-animTime*43,360.f);
    for (const auto& id : balloons) {
        auto& orb = w.get(id);
        const float t = animTime + orb.properties.at("phase").get<float>();
        orb.position.y = orb.properties.at("baseY").get<float>() + .76f*std::sin(t*.37f);
        orb.rotation = {2*std::sin(t*.277f),std::fmod(t*4,360.f),-5*std::cos(t*.35f)};
    }
    for (int i = 0; i < birdCount; ++i) {
        auto& bird = w.get("swift_"+std::to_string(i));
        const float t = animTime*.171f+.094f*i+3.74f+(i>4 ? 2.7f : 0);
        const float radius = 17.44f+i*.53f;
        bird.position = {radius*std::sin(t),6.73f+1.12f*std::sin(3*t)+.36f*(i%3),radius*std::cos(t)};
        bird.rotation = {5.7f*std::cos(3*t),glm::degrees(t)-90,16.6f*std::sin(t*4)};
    }
}

void Vale::burst(Context& c, Vec3 position, Color color, int count, float strength) {
    for (int i = 0; i < count; ++i) {
        const float a = c.random(0,tau);
        const float r = c.random(.39f,2.19f)*strength;
        Particle mote;
        mote.in3D = true;
        mote.position = position;
        mote.velocity = {std::cos(a)*r, c.random(.62f,3.5f)*strength, std::sin(a)*r};
        mote.acceleration = {0,-4.2f,0};
        mote.size = c.random(.107f,.292f);
        mote.endSize = .014f;
        mote.color = i%4 == 0 ? hex("fff2c9") : color;
        mote.endColor = Color(Vec3(mote.color),0);
        mote.life = c.random(.58f,1.37f);
        mote.spin = c.random(-182,182);
        mote.rotation = c.random(0,180);
        mote.texture = i%4 == 0 ? "" : star;
        c.emit(mote);
    }
}

void Vale::ambient(Context& c) {
    const Vec3 p = c.world.get("player").position;
    if (c.frame%4 == 0) {
        // Drifting leaves and pollen around the player, using the replay seed.
        Particle mote;
        mote.in3D = true;
        // Keep RNG calls in list initializers. Function arguments may run in
        // opposite orders under MSVC and Clang, changing a seeded replay.
        mote.position = p+Vec3{c.random(-8,5),c.random(.61f,5.2f),c.random(-8,3.5f)};
        mote.velocity = {c.random(.51f,1.83f),c.random(-.64f,-.17f),c.random(-.51f,.53f)};
        mote.size = c.random(.061f,.179f);
        mote.endSize = .046f;
        mote.color = c.frame%16 == 0 ? hex("f97e40") : hex("ffe385");
        mote.endColor = Color(Vec3(mote.color),0);
        mote.life = c.random(1.7f,4.4f);
        mote.spin = c.random(-190,190);
        mote.rotation = c.random(0,180);
        mote.texture = c.frame%12 == 0 ? star : leaf;
        c.emit(mote);
    }
    if (phase == Phase::Roam && c.frame%2 == 0 && (gliding || feathers == featherCount)) {
        Particle wake;
        wake.in3D = true;
        wake.texture = star;
        wake.position = p+Vec3{c.random(-.39f,.39f),gliding ? .69f : .18f,c.random(-.21f,.21f)};
        wake.velocity = {c.random(-.9f,.9f),c.random(.1f,.52f),c.random(-.7f,.71f)};
        wake.color = feathers == featherCount ? hex("fff080") : hex("b1fff3");
        wake.size = .169f;
        wake.life = .56f;
        wake.spin = 151;
        c.emit(wake);
    }
    if (phase == Phase::Roam && c.frame%13 == 0) {
        for (int i = 0; i < featherCount; ++i) {
            auto& plumage = c.world.get(featherId(i));
            if (!plumage.visible || glm::distance(plumage.position,p)>16) continue;
            Particle shine;
            shine.in3D = true;
            shine.position = plumage.position+Vec3{c.random(-.33f,.34f),c.random(-.31f,.24f),0};
            shine.velocity = {0,.57f,0};
            shine.size = .17f;
            shine.endSize = .03f;
            shine.color = hex("fff1a3");
            shine.life = .83f;
            shine.texture = star;
            c.emit(shine);
        }
    }
    if (order.size() == notes.size() && c.frame%3 == 0) {
        const float a = c.random(0,tau);
        const float r = phase == Phase::Won ? 1.91f : 1.47f;
        Particle wish;
        wish.in3D = true;
        wish.position = above(gate+Vec2(std::sin(a)*r,std::cos(a)*r),.26f);
        wish.size = c.random(.13f,.24f);
        wish.endSize = .02f;
        wish.velocity = {-.55f*std::cos(a),c.random(1.36f,2.91f),.55f*std::sin(a)};
        wish.color = notes[(c.frame/3)%notes.size()].accent;
        wish.life = 1.58f;
        wish.spin = 85;
        wish.texture = star;
        c.emit(wish);
    }
}
} // namespace vale
