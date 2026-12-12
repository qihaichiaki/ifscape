#include "vale.hpp"

#include <stdexcept>

namespace ifscape {
std::unique_ptr<Game> createGame() { return std::make_unique<vale::Vale>(); }
}

namespace vale {
namespace {
std::string phaseName(Phase phase) {
    switch (phase) {
        case Phase::Menu: return "menu";
        case Phase::Guide: return "guide";
        case Phase::Roam: return "playing";
        case Phase::Paused: return "paused";
        case Phase::Echo: return "echo";
        case Phase::Won: return "won";
    }
    throw std::logic_error("invalid Vale phase");
}
}

void Vale::start(Context& c) {
    auto& w = c.world;
    titleCamera = w.camera3d;
    lastSafe = spawn = w.get("player").position;
    gate = ground(w.get("gate").position);
    auto& map = w.properties;
    for (const auto& row : map.at("islands"))
        islands.push_back({{row.at(0).get<float>(),row.at(1).get<float>()},row.at(2).get<float>()});
    for (const auto& row : map.at("bridges"))
        bridges.push_back({{row.at(0).get<float>(),row.at(1).get<float>()},
                           {.5f*row.at(2).get<float>(),.5f*row.at(3).get<float>()}});
    if (islands.empty())
        throw std::invalid_argument("Vale requires a home island in properties.islands");
    for (const auto& [id,obj] : w.entities()) {
        if (obj.properties.contains("canopy"))
            trees.push_back({ground(obj.position), obj.properties.at("canopy").get<float>(),
                             obj.properties.value("lowBranches",false)});
    }
    if (map.at("notes").size() != notes.size())
        throw std::invalid_argument("Vale requires three instrument ids in scene properties.notes");
    for (size_t i = 0; i < notes.size(); ++i) {
        auto& n = notes[i];
        n.id = map.at("notes").at(i).get<std::string>();
        const auto& tower = w.get(n.id);
        n.title = tower.properties.at("name").get<std::string>();
        n.accent = hex(tower.properties.at("color").get<std::string>());
        n.center = ground(tower.position);
    }
    balloons = map.at("balloons").get<std::vector<std::string>>();
    birdCount = map.at("birdCount").get<int>();
    featherCount = map.at("featherCount").get<int>();
    const Json history = c.load("journey", Json::object());
    if (history.is_object()) {
        if (history.contains("best") && history["best"].is_number()) bestTime = history["best"].get<float>();
        if (history.contains("muted") && history["muted"].is_boolean()) muted = history["muted"].get<bool>();
    }
    setVolume(c);
    c.audio.music(sound("silk_wind"), option(c,"musicVolume",.32f,0,1));
    publish(c);
}

void Vale::setVolume(Context& c) const {
    const float amount = phase == Phase::Paused ? .48f : 1.f;
    c.audio.volume(muted ? 0.f : amount * option(c,"volume",.83f,0,1));
}

void Vale::begin(Context& c) {
    c.frozen = false;
    c.particles.clear();
    phase = Phase::Roam;
    order.clear();
    sails = 0;
    feathers = rescues = matched = mistakes = foot = 0;
    playTime = fanfare = poseTime = noticeTime = fall = bob = yaw = pitch = zoom = footTimer = 0;
    inReach = -1;
    byGate = onBridge = gliding = spent = false;
    hudVisible = true;
    wind = 1;
    viewRadius = option(c,"cameraDistance",5.6f,3.5f,7.75f);
    auto& w = c.world;
    auto& player = w.get("player");
    player.position = lastSafe = spawn;
    player.body3d->velocity = Vec3(0);
    auto& avatar = w.get("courier");
    avatar.rotation = Vec3(0);
    avatar.position = {0,.03f,0};
    avatar.mesh->play("idle");
    w.get("gate_halo").visible = false;
    w.get("sails").visible = false;
    for (auto& n : notes) {
        n.lit = false;
        n.pulse = 0;
        w.get(n.id).properties["lit"] = false;
        w.get(n.id+"_halo").visible = false;
    }
    for (int i = 0; i < featherCount; ++i)
        w.get(featherId(i)).visible = true;
    c.audio.play(sound("page"),.65f);
    c.post("journey.begin");
}

void Vale::message(std::string text, float duration) {
    notice = std::move(text);
    noticeTime = duration;
}

void Vale::playNote(Context& c, int i, bool spatial) {
    auto& tone = notes[i];
    tone.pulse = 1.4f;
    const std::string file = sound("bell_" + std::to_string(i+1));
    if (spatial)
        c.audio.spatial(file, above(tone.center,1.65f), c.world.get("player").position, .94f, 13);
    else
        c.audio.play(file, .79f, (i-1)*.38f);
}

void Vale::interact(Context& c) {
    if (inReach >= 0) {
        auto& n = notes[inReach];
        playNote(c,inReach,true);
        poseTime = 1.12f;
        const Vec2 direction = n.center - ground(c.world.get("player").position);
        auto& avatar = c.world.get("courier");
        avatar.rotation.y = glm::degrees(std::atan2(-direction.x,-direction.y));
        avatar.mesh->time = 0;
        const Vec2 edge = n.center-direction*(.65f/std::max(.65f,glm::length(direction)));
        burst(c,above(edge,2.05f),n.accent,n.lit ? 17 : 42,1.43f);
        if (n.lit) return;
        n.lit = true;
        c.world.get(n.id).properties["lit"] = true;
        c.world.get(n.id+"_halo").visible = true;
        order.push_back(inReach+1);
        wind = 1;
        c.post("bell.rang",{{"id",n.id},{"order",order}});
        if (order.size() == notes.size()) {
            c.world.get("gate_halo").visible = true;
            message("三道风声已齐，回到云门合奏",3.5f);
        } else {
            message("听见了" + n.title + "的回声");
        }
    } else if (byGate && order.size() == notes.size()) {
        phase = Phase::Echo;
        gliding = false;
        matched = 0;
        mistakeTime = 0;
        poseTime = 0;
        c.world.get("player").body3d->velocity = Vec3(0);
        c.audio.play(sound("page"),.6f);
        c.post("gate.ready",order);
    }
}

void Vale::echo(Context& c, int key) {
    playNote(c,key,false);
    if (order.at(matched) != key+1) {
        mistakeTime = 1.07f;
        matched = order.front() == key+1 ? 1 : 0;
        ++mistakes;
        c.audio.play(sound("retry"),.48f);
        c.post("gate.retry",key+1);
        return;
    }
    mistakeTime = 0;
    ++matched;
    burst(c,above(gate,1.49f),notes[key].accent,24,1.16f);
    c.post("gate.note",key+1);
    if (matched == int(order.size())) win(c);
}

void Vale::win(Context& c) {
    phase = Phase::Won;
    fanfare = 0;
    if (bestTime <= 0 || playTime < bestTime) bestTime = playTime;
    c.save("journey",{{"best",bestTime},{"muted",muted}});
    auto& avatar = c.world.get("courier");
    auto& player = c.world.get("player");
    player.position = above(gate + Vec2(0,1.17f),0);
    player.body3d->velocity = Vec3(0);
    avatar.rotation = {0,151,0};
    avatar.position = {0,.03f,0};
    c.audio.play(sound("open"),.84f);
    c.post("journey.complete",{{"elapsed",playTime},{"feathers",feathers},{"rescues",rescues}});
    for (const auto& n : notes) burst(c,above(gate,2.72f),n.accent,32,1.6f);
}

void Vale::update(Context& c, float delta) {
    const auto& in = c.input;
    const bool back = in.pressed("ESCAPE");
    const bool enter = in.pressed("ENTER");
    const bool options = phase != Phase::Roam || hudVisible;
    if (in.pressed("M") || (options && c.clicked(layout::mute))) {
        muted = !muted;
        c.save("journey",{{"best",bestTime},{"muted",muted}});
        setVolume(c);
    }
    switch (phase) {
        case Phase::Menu:
            if (enter || in.pressed("SPACE") || c.clicked(layout::embark)) begin(c);
            else if (in.pressed("H") || c.clicked(layout::guide)) phase = Phase::Guide;
            break;
        case Phase::Guide:
            if (back || enter || in.pressed("H") || c.clicked(layout::back)) phase = Phase::Menu;
            break;
        case Phase::Roam:
            if (in.pressed("TAB")) hudVisible = !hudVisible;
            if (back || in.pressed("P") || (hudVisible && c.clicked(layout::pause))) {
                phase = Phase::Paused;
                c.frozen = true;
                setVolume(c);
                break;
            }
            playTime += delta;
            noticeTime = std::max(0.f,noticeTime-delta);
            poseTime = std::max(0.f,poseTime-delta);
            move(c,delta);
            if (fall < .1f && (in.pressed("E") || (hudVisible && c.clicked(layout::action)))) interact(c);
            break;
        case Phase::Paused:
            if (back || enter || in.pressed("P") || c.clicked(layout::resume)) {
                phase = Phase::Roam;
                c.frozen = false;
                setVolume(c);
            } else if (in.pressed("R") || c.clicked(layout::restart)) c.reset();
            break;
        case Phase::Echo:
            playTime += delta;
            mistakeTime = std::max(0.f,mistakeTime-delta);
            if (back || c.clicked(layout::cancel)) {
                phase = Phase::Roam;
                break;
            }
            for (int i = 0; i < int(notes.size()); ++i) {
                if (in.pressed(std::to_string(i+1)) || c.clicked(layout::key(i))) {
                    echo(c,i);
                    break;
                }
            }
            break;
        case Phase::Won:
            fanfare += delta;
            if (enter || in.pressed("R") || c.clicked(layout::replay)) begin(c);
            else if (back || c.clicked(layout::menu)) c.reset();
            break;
    }
    if (!c.frozen) {
        animTime += delta;
        animate(c,delta);
    }
}

void Vale::afterPhysics(Context& c, float delta) {
    if (phase == Phase::Roam) checkRoute(c,delta);
    if (!c.frozen) {
        dress(c,delta);
        follow(c,delta);
        ambient(c);
    }
    publish(c);
}

void Vale::publish(Context& c) const {
    const auto& avatar = c.world.get("courier");
    const std::string near = inReach >= 0 ? notes[inReach].id : byGate ? "gate" : "";
    c.state = {
        {"phase",phaseName(phase)}, {"elapsed",playTime}, {"best",bestTime},
        {"bells",order.size()}, {"order",order}, {"matched",matched}, {"mistakes",mistakes},
        {"feathers",feathers}, {"featherCount",featherCount}, {"rescues",rescues},
        {"near",near}, {"bridge",onBridge}, {"falling",fall>.17f},
        {"wind",wind}, {"gliding",gliding}, {"muted",muted}, {"hud",hudVisible},
        {"yaw",glm::degrees(yaw)}, {"animation",avatar.mesh->animation}
    };
}
} // namespace vale
