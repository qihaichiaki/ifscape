#include "vale.hpp"

namespace vale {
namespace {
bool onDeck(Vec2 point, const Bridge& deck, float margin) {
    const auto d = glm::abs(point-deck.center);
    return d.x < deck.halfSize.x-margin && d.y < deck.halfSize.y-margin;
}

float damp(float x, float target, float response, float seconds) {
    return target + (x-target)*std::exp(-response*seconds);
}
}

bool Vale::surface(Vec2 p, float margin) const {
    for (const auto& area : islands)
        if (glm::length(p-area.center) < area.radius-margin) return true;
    for (const auto& deck : bridges)
        if (onDeck(p,deck,margin)) return true;
    return false;
}

void Vale::move(Context& c, float seconds) {
    auto& in = c.input;
    auto& body = *c.world.get("player").body3d;
    if (in.mouseHeld("RIGHT") && !in.mousePressed("RIGHT")) {
        yaw -= in.delta.x * .0051f;
        pitch = std::clamp(pitch+in.delta.y*.0056f,-.15f,.56f);
    }
    yaw += (float(in.held("Z")) - float(in.held("X"))) * 2.34f*seconds;
    zoom = std::clamp(zoom-.34f*in.wheel,-1.94f,1.96f);
    if (in.pressed("C")) yaw = pitch = zoom = 0;

    auto axis = [&](const char* key, const char* arrow) { return float(in.held(key) || in.held(arrow)); };
    Vec2 wish{axis("D","RIGHT")-axis("A","LEFT"), axis("S","DOWN")-axis("W","UP")};
    const bool walking = glm::length(wish) > .1f;
    if (walking) wish = rotate(glm::normalize(wish),yaw);

    const bool hold = in.held("SPACE") || in.held("SHIFT");
    if (!hold) spent = false;
    const bool wantFlight = walking && hold && !spent && wind > .001f && fall < .17f;
    if (wantFlight && !gliding) {
        c.audio.play(sound("wind"),.58f);
        burst(c,c.world.get("player").position+Vec3(0,.38f,0),hex("b2fff0"),8);
    }
    gliding = wantFlight;
    if (gliding) {
        const float bonus = feathers == featherCount ? 1.25f : 1.f;
        wind = std::max(0.f,wind-seconds/(bonus*option(c,"glideSeconds",1.75f,.3f,10)));
        if (wind < .001f) spent = true;
    } else if (fall == 0) {
        wind = std::min(1.f,wind+seconds*option(c,"windRecharge",.47f,.05f,4));
    }
    if (fall >= .17f) {
        body.velocity = {0,-(fall-.12f)*15,0};
        return;
    }
    const float speed = gliding ? option(c,"glideSpeed",9.3f,2,16) : option(c,"walkSpeed",5,.5f,12);
    const Vec3 next = above(wish,0)*speed;
    body.velocity = glm::mix(body.velocity,next,1-std::exp(-19.f*seconds));
    if (!walking && glm::length(body.velocity)<.024f) body.velocity = Vec3(0);
    if (walking) poseTime = 0;
}

void Vale::checkRoute(Context& c, float delta) {
    auto& player = c.world.get("player");
    Vec2 p = ground(player.position);
    onBridge = false;
    for (const auto& deck : bridges)
        if (onDeck(p,deck,0)) onBridge = true;

    // Physical colliders handle walls and trunks. The cliff boundary is open:
    // a held gust can cross it, otherwise the courier goes home on a cloud.
    const bool supported = surface(p);
    if (!supported && !gliding) {
        const float old = fall;
        fall += delta;
        if (old < .17f && fall >= .17f) c.audio.play(sound("lift"),.69f);
        if (fall > .72f) {
            ++rescues;
            fall = 0;
            wind = 1;
            player.body3d->velocity = Vec3(0);
            player.position = lastSafe;
            p = ground(player.position);
            burst(c,player.position+Vec3(0,.61f,0),hex("d2ffef"),27);
            message("云朵接住了你。按住空格，乘风滑翔");
            c.post("courier.rescue",rescues);
        }
    } else {
        fall = 0;
        player.position.y = 0;
        if (!onBridge && !gliding && surface(p,1.17f)) lastSafe = player.position;
    }

    inReach = -1;
    for (int i = 0; i < int(notes.size()); ++i) {
        if (glm::length(notes[i].center-p) < option(c,"bellRange",2.84f,1.7f,5)) inReach = i;
    }
    byGate = glm::length(gate-p) < 2.29f;
    for (int i = 0; i < featherCount; ++i) {
        auto& item = c.world.get(featherId(i));
        if (!item.visible || !c.touching("player",item.id)) continue;
        item.visible = false;
        ++feathers;
        wind = 1;
        spent = false;
        c.audio.spatial(sound("feather"),item.position,player.position,.72f);
        burst(c,item.position,hex("ffe57c"),17);
        c.post("feather.found",i);
        if (feathers == featherCount) message("金羽集齐，滑翔时间增加四分之一");
    }
}

void Vale::dress(Context& c, float delta) {
    auto& hero = c.world.get("courier");
    if (phase == Phase::Menu || phase == Phase::Guide) return;
    auto& wings = c.world.get("sails");
    sails = damp(sails,gliding ? 1.f : 0.f,16,delta);
    wings.visible = sails > .05f;
    wings.scale = {.15f+.85f*sails,1,.26f+.74f*sails};
    wings.rotation.z = 4.3f*std::sin(animTime*5.81f);
    wings.mesh->emissive = feathers == featherCount ? .37f : .065f;
    if (phase == Phase::Won) {
        hero.mesh->play("celebrate");
        return;
    }
    const auto& player = c.world.get("player");
    const Vec2 velocity = ground(player.body3d->velocity);
    const float speed = glm::length(velocity);
    if (speed > .15f && poseTime <= 0) {
        const float target = glm::degrees(std::atan2(-velocity.x,-velocity.y));
        float turn = std::remainder(target-hero.rotation.y,360.f);
        hero.rotation.y = std::remainder(hero.rotation.y+turn*(1-std::exp(-23.f*delta)),360.f);
    }
    const float height = (onBridge ? .075f : .028f)
        + (gliding ? .61f + .083f*std::sin(animTime*5.9f) : 0);
    hero.position.y = damp(hero.position.y,height,11,delta);
    if (gliding || fall>.17f) hero.mesh->play("glide");
    else if (poseTime > 0) hero.mesh->play("chime",false);
    else if (speed > .22f) hero.mesh->play("run",true,std::clamp(speed*.22f,.51f,1.53f));
    else hero.mesh->play("idle");

    footTimer -= delta;
    if (speed>1.8f && !gliding && fall==0 && footTimer<=0) {
        foot ^= 1;
        c.audio.play(sound(onBridge ? "plank" : foot ? "step_1" : "step_0"),.263f,foot ? -.11f : .11f);
        footTimer = .307f/std::clamp(speed*.22f,.5f,1.61f);
    }
}

void Vale::follow(Context& c, float delta) {
    auto& eye = c.world.camera3d;
    if (phase == Phase::Menu || phase == Phase::Guide) {
        eye = titleCamera;
        eye.eye.x += .109f*std::sin(animTime*.37f);
        eye.eye.y += .058f*std::sin(animTime*.47f);
        return;
    }
    const Vec2 p = ground(c.world.get("player").position);
    if (phase == Phase::Won) {
        eye.eye = above(p+Vec2(-1.64f+.224f*std::sin(fanfare*.43f),4.18f),1.59f);
        eye.target = above(p+Vec2(-1.75f,-1.7f),1.23f);
        eye.fov = 47;
        return;
    }
    const Vec2 behind = rotate({0,1},yaw);
    // Frame the vane and the courier together without rotating the player's
    // movement axes. Orbiting away or walking past the wind tower releases it.
    float tower = 0;
    Vec2 focusShift{0};
    for (const auto& note : notes) {
        const Vec2 offset = note.center-p;
        const float range = glm::length(offset);
        if (range < .02f || range > 5.23f) continue;
        const float facing = glm::dot(behind,offset)/range;
        tower = (1-glm::smoothstep(2.2f,5.23f,range)) * (1-glm::smoothstep(.17f,.83f,facing));
        focusShift = offset*(.46f*tower);
    }
    const float desired = std::clamp(option(c,"cameraDistance",5.6f,3.5f,7.75f)+zoom,3.45f,8.9f) + 1.47f*tower;
    float elevation = 1.34f+desired*(.319f+pitch)+.39f*tower;
    float reach = desired;
    // A broad tree can be viewed under its crown. A conifer has branches down
    // to the ground, so shorten the arm as it approaches the edge of its crown.
    for (const auto& canopy : trees) {
        const float along = glm::dot(canopy.center-p,behind);
        const float gap = glm::length(p+std::clamp(along,0.f,desired)*behind-canopy.center);
        if (canopy.low && along>0) {
            const float limit = std::max(.37f,along-canopy.radius-.29f);
            const float blend = glm::smoothstep(canopy.radius+.08f,canopy.radius+.66f,gap);
            reach = std::min(reach,glm::mix(limit,desired,blend));
            continue;
        }
        const float blend = glm::smoothstep(canopy.radius,canopy.radius+1.09f,gap);
        elevation = glm::mix(std::min(elevation,1.93f), elevation, blend);
    }
    bob = damp(bob,gliding ? .39f : 0.f,8,delta);
    const Vec3 focus = above(p,1.51f+bob);
    const Vec3 arm = above(behind*desired,elevation-1.51f);
    // Solid structures still use actual physics, including custom objects.
    if (auto hit = c.raycast(focus,arm,glm::length(arm),"player")) {
        reach = std::min(reach,std::max(.37f,hit->distance*desired/glm::length(arm)-.36f));
    }
    viewRadius = std::min(reach,damp(viewRadius,reach,6,delta));
    const float clear = glm::smoothstep(.43f,3.58f,viewRadius);
    const float h = glm::mix(3.58f,elevation,clear);
    const float space = glm::smoothstep(2.65f,desired,viewRadius);
    const float lift = .93f+.55f*clear+1.15f*tower*space+bob;
    eye.eye = above(p+behind*viewRadius,h+bob);
    eye.target = above(p+focusShift*space-behind*(1.48f*clear),lift);
    eye.fov = glm::mix(62.f,56.f+7*tower,clear)+bob*8;
}
} // namespace vale
