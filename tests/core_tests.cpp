#include <ifscape/ifscape.hpp>
#include "core/timing.hpp"
#include "physics/physics.hpp"
#include "audio/audio.hpp"
#include "core/runtime.hpp"
#include <iostream>
#include <limits>
#include <stdexcept>
using namespace ifscape;

namespace ifscape {
namespace {
struct Fixture : Game {
    inline static int discarded=0;
    void start(Context& c) override {
        c.state["seeded"]=c.random();
        c.state["phase"]="start";
        if (c.world.name=="bad") {
            c.save("slot",9);
            c.quit();
            throw std::runtime_error("reject startup");
        }
        if (c.world.name=="writing") {
            c.save("slot",11);
            c.state["preview"]=c.load("slot");
        }
        if (c.world.name=="invalidAfterStart") {
            c.save("slot",55);
            c.world.get("player").body2d.emplace().size.x=0;
        }
    }
    void stop(Context& c) override {
        if (c.world.name=="invalidAfterStart") {
            ++discarded;
            c.save("slot",77);
        }
        c.quit();
        c.scene("never.json");
    }
    void update(Context& c,float) override {
        if (c.clicked({1,1,10,10})) c.state["phase"]="click";
        if (c.input.held("A")) c.world.get("player").position.x+=c.config.at("step").get<float>();
        if (c.input.pressed("Q")) c.scene("second.json");
        if (c.input.pressed("F")) c.emit(Particle{});
        if (c.input.pressed("P")) c.post("entered",c.frame);
    }
};
}
std::unique_ptr<Game> createGame() { return std::make_unique<Fixture>(); }
} // namespace ifscape
namespace {
int checks = 0;
void check(bool ok, const char* label) {
    ++checks;
    if (!ok) throw std::runtime_error(label);
}
template<class F> void rejects(F fn, const char* label) {
    try { fn(); } catch (const std::exception&) { check(true,label); return; }
    check(false,label);
}
void worldTests() {
    const auto source = Json::parse(R"({
      "name":"nest","prefabs":{"leaf":{"sprite":{"size":[10,12],"color":"#deadbeef"},"properties":{"n":7}}},
      "entities":[{"id":"root","position":[2,3,0],"rotation":[0,0,90],"scale":[2,2,2]},
      {"id":"bud","parent":"root","prefab":"leaf","position":[4,0,0],"sprite":{"layer":3}}]})");
    World w = World::fromJson(source);
    check(glm::length(Vec3(w.matrix("bud")[3])-Vec3(2,11,0))<1e-4f,"hierarchy TRS");
    check(w.get("bud").properties.at("n")==7 && w.get("bud").sprite->layer==3 &&
          w.get("bud").sprite->size.y==12,"nested prefab overrides");
    check(World::fromJson(w.toJson()).toJson()==w.toJson(),"world round trip");
    check(w.create("sprout","leaf").sprite->color==hex("#deadbeef"),"runtime prefab");
    rejects([&]{ w.create("root"); },"duplicate");
    rejects([&]{ w.create("invalid","missing"); },"unknown template");
    check(!w.find("invalid"),"failed spawn leaves no object");
    w.get("root").parent="bud";
    rejects([&]{ w.validate(); },"cycle");
    w.get("root").parent.clear();
    w.destroy("root");
    check(w.entities().size()==1 && w.find("sprout"),"recursive removal");
    auto j = source;
    j["entities"][1]["parent"]="absent";
    rejects([&]{ World::fromJson(j); },"unknown parent");
    j=source; j["entities"][1]["sprite"]["frames"]=4;
    rejects([&]{ World::fromJson(j); },"invalid atlas");
    j=source; j["entities"][0]["body3d"]={{"size",{1,0,1}}};
    rejects([&]{ World::fromJson(j); },"degenerate body");
    rejects([]{ hex("red"); },"invalid color");
    rejects([]{ hex("#zz0000"); },"invalid hex");
    check(std::abs(hex("#12345680",.5f).a-64.f/255)<1e-6f,"alpha");
    Mesh mesh; mesh.play("run"); mesh.time=2; mesh.play("run");
    check(mesh.time==2,"continuing animation");
    mesh.play("idle",false);
    check(!mesh.loop && mesh.time==0,"switch animation");
}
void assetTests() {
    const fs::path folder = pathFromUtf8(TEST_OUTPUT);
    const auto before = Assets::liveBytes();
    {
        Assets assets({folder});
        writeJsonFile(folder/"map.json",{{"message","若境"}});
        check(assets.json("map.json").at("message")=="若境","UTF-8 files");
        (void)assets.text("map.json");
        check(assets.stats().at("hits")==1 && Assets::liveFiles()==1,"shared cache");
        rejects([&]{ assets.bytes("../map.json"); },"restrict paths");
        rejects([&]{ assets.bytes("/absolute"); },"reject absolute");
        rejects([&]{ assets.bytes("missing.png"); },"missing file");
        check(assetExtension("assets/a.b/TEST.PnG")==".png" && assetExtension("a.b/x").empty(),
              "preload recognizes mixed-case extensions only on the file");
        writeBytes(folder/"broken.json",Bytes{'{'});
        const auto bytes=Assets::liveBytes();
        rejects([&]{ assets.json("broken.json"); },"reject truncated JSON");
        check(Assets::liveBytes()==bytes && Assets::liveFiles()==1,"malformed JSON not cached");
        writeJsonFile(folder/"broken.json",{{"repaired",true}});
        check(assets.json("broken.json")["repaired"]==true,"repair invalid JSON without clearing healthy files");
        Saves saves(false); saves.configure(folder,"test");
        saves.save("slot",1); saves.save("slot",2);
        check(saves.load("slot",0)==2,"save replacement");
        Saves dry(true); dry.configure(folder,"test");
        check(dry.load("slot",0)==0,"sandbox isolated");
        dry.save("slot",3); check(dry.load("slot",0)==3 && saves.load("slot",0)==2,"no mutation");
        rejects([&]{ dry.save("../slot",1); },"storage keys");

        // 48 kHz mono PCM, four samples with alternating polarities.
        const Bytes sound = {'R','I','F','F',44,0,0,0,'W','A','V','E','f','m','t',' ',16,0,0,0,
            1,0,1,0,128,187,0,0,0,119,1,0,2,0,16,0,'d','a','t','a',8,0,0,0,0,64,0,192,0,64,0,192};
        writeBytes(folder/"ping.wav",sound);
        Sound audio(assets);
        audio.music("ping.wav",1,true); audio.volume(.5f);
        float data[16]{};
        audio.mix(data,8);
        check(data[0]>.2f && data[0]==data[8] && data[2]<-.2f,"PCM loop and gain");
        audio.stopMusic(); audio.spatial("ping.wav",{.5f,0,0},{0,0,0},1,1);
        audio.mix(data,8);
        check(data[1]>data[0] && data[8]==0,"spatial playback and stop");
        check(audio.stats().at("clips")==1,"sample reuse");
        const auto decoded=Sound::liveDecodedBytes();
        Sound next(assets,&audio);
        next.music("ping.wav",1,true); next.mix(data,8);
        check(decoded>0 && Sound::liveDecodedBytes()==decoded && data[0]>0,"share immutable PCM on restart");
        rejects([&]{ audio.preload("map.json"); },"decode diagnostics");
        Context ctx(audio);
        ctx.reseed(123); float r=ctx.random(); ctx.reseed(123);
        check(r==ctx.random() && r>=0 && r<1,"seed repeatability");
        ctx.world.camera2d.zoom=2;ctx.world.camera2d.center={60,100};
        check(ctx.worldToScreen(ctx.screenToWorld({7,9}))==Vec2(7,9),"camera inversion");
        check(glm::length(Vec2(ctx.project(ctx.world.camera3d.target))-Vec2(640,360))<.01f,"camera projection");
        ctx.post("ping",5); check(ctx.events.at(0).data==5,"event payload");
    }
    check(Assets::liveBytes()==before && Assets::liveFiles()==0 && Sound::liveDecodedBytes()==0,"release");
}
void runtimeTests() {
    auto base=pathFromUtf8(TEST_OUTPUT)/"game";
    const auto file=base/"scenes/demo.json";
    writeJsonFile(base/"game.json",Json::parse(R"({"id":"demo","width":320,"height":180,"scene":"scenes/demo.json","config":{"step":3}})"));
    Json scene=Json::parse(R"({"name":"demo","entities":[{"id":"player","sprite":{"columns":4,"frames":4,"fps":12}}]})");
    writeJsonFile(file,scene);
    scene["name"]="other";
    writeJsonFile(base/"second.json",scene);
    Runtime app({base},GraphicsFactory{},true);
    app.start("scenes/demo.json",91);
    const auto duplicate=Json::parse(R"({"steps":[{"op":"advance","frames":3},
        {"op":"capture","name":"Menu"},{"op":"capture","name":"menu"}]})");
    const auto denied=app.control(duplicate,base);
    check(!denied.at("ok").get<bool>() && denied.at("captures").empty() &&
          denied.at("errors").at(0)=="duplicate capture name" && app.context().frame==0,
          "capture names checked before executing a batch");
    const auto reserved=app.control({{"op","capture"},{"name","Lpt3"}},base);
    check(reserved.at("errors").at(0)=="reserved capture name","portable direct capture");
    app.beginRecording();
    app.context().input.physicalKey("A",17,true);
    app.context().input.physicalKey("A",42,true);
    app.context().input.physicalKey("A",17,false);
    app.tick(); app.tick();
    app.context().input.move({3,6});
    app.context().input.button("LEFT",true);
    app.context().input.move({40,40});
    app.context().input.scroll(2);
    app.tick();
    app.context().input.clear();
    app.tick();
    auto captured=app.inspect(), trace=app.recording();
    check(captured["state"]["phase"]=="click","recorded click stays at press position");
    check(trace["recordedTicks"]==4 && trace["steps"][1]["frames"]==2,"compress recorded steps");
    auto playback=app.replay(trace,base);
    check(playback["ok"]==true && playback["final"]["state"]==captured["state"] &&
          playback["final"]["entities"]==captured["entities"] &&
          playback["final"]["input"]==captured["input"],"play recorded events");
    rejects([&]{ app.recording(); },"recording opt-in");
    auto script=Json::parse(R"({"seed":0,"steps":[
      {"op":"pause","value":true},{"op":"advance","frames":66},{"op":"assert","path":"/frame","eq":0},
      {"op":"set","path":"/config/step","value":5},
      {"op":"mouse","x":4,"y":7,"button":"LEFT","down":true},{"op":"key","key":"A","down":true},
      {"op":"step","frames":2},{"op":"assert","path":"/state/phase","eq":"click"},
      {"op":"pause","value":false},{"op":"advance","frames":4},{"op":"snapshot","name":"walk"},
      {"op":"assert","path":"/entities/player/position/0","near":30,"tolerance":0.01},
      {"op":"assert","path":"/entities/player/sprite/frame","eq":1},
      {"op":"tap","key":"F"},{"op":"assert","path":"/particles","eq":1},
      {"op":"advance","frames":61},{"op":"assert","path":"/particles","eq":0},
      {"op":"reset"},{"op":"assert","path":"/entities/player/position/0","eq":0},
      {"op":"tap","key":"Q"},{"op":"assert","path":"/name","eq":"other"},
      {"op":"scene","path":"scenes/demo.json"},{"op":"assert","path":"/frame","eq":0},
      {"op":"benchmark","frames":18,"warmup":2}
    ]})");
    Json result=app.replay(script,base);
    if (!result.at("ok").get<bool>()) std::cerr<<result.dump(2)<<std::endl;
    check(result.at("ok").get<bool>() && result["assertions"].size()==9,"script semantics");
    check(result["snapshots"].at(0)["state"]["frame"]==6 && result["final"]["frame"]==20,"snapshots");
    check(result["benchmark"]["totalMs"]>0,"benchmark");
    check(app.replay(script,base)["final"]["state"]==result["final"]["state"],"repeatable seeded replay");
    check(!app.replay(Json::parse(R"({"steps":[{"op":"assert","path":"/missing","eq":1}]})"),base)["ok"].get<bool>(),"failed assertion");
    check(!app.replay(Json::parse(R"({"steps":[{"op":"capture","name":"headless"}]})"),base)["ok"].get<bool>(),"reject headless capture");
    app.setViewport(400,400);
    check(glm::length(app.pointer({200,200})-Vec2(160,90))<1.f,"viewport inverse");
    writeJsonFile(file,Json::object());
    app.context().input.key("F5",true); app.tick();
    check(app.context().world.name=="demo" && app.inspect()["errors"].size()==1,"rollback reload");
    scene["name"]="edited"; writeJsonFile(file,scene);
    app.context().input.key("F5",false); app.tick();
    app.context().input.key("F5",true); app.tick();
    check(app.context().world.name=="edited" && app.context().frame==0,"live reload");
    app.control({{"op","pause"},{"value",true}});
    app.context().save("slot",7);
    scene["name"]="bad"; writeJsonFile(file,scene);
    auto generation=app.inspect()["generation"];
    auto bad=app.control({{"op","reload"}});
    check(!bad.at("ok").get<bool>() && app.active() && app.context().world.name=="edited" &&
          bad["final"]["generation"]==generation,"failed start cannot quit active player");
    check(app.context().load("slot")==7,"failed start cannot overwrite saves");
    scene["name"]="invalidAfterStart"; writeJsonFile(file,scene);
    const auto beforeAbort=app.released();
    auto abort=app.control({{"op","reload"}});
    check(abort["ok"]==false && Fixture::discarded==1 && app.released()==beforeAbort,
          "post-start failure balances stop and cache ownership");
    check(app.context().load("slot")==7 && app.inspect()["generation"]==generation,
          "discarded stop cannot overwrite save or commit generation");
    scene["name"]="writing"; writeJsonFile(file,scene);
    app.reset();
    check(app.context().world.name=="edited" && app.context().load("slot")==7,"reset uses approved data");
    app.start("scenes/demo.json");
    check(app.context().load("slot")==11 && app.context().state["preview"]==11,"startup save commit");
    check(app.inspect()["paused"]==true,"reload keeps debug pause");
    app.tick();
    check(app.active() && app.context().frame==1 && app.context().world.name=="writing","stop isolated from successor");
    writeJsonFile(base/"game.json",{{"width",320},{"height",180},{"id","other"},{"scene","second.json"}});
    rejects([&]{ app.start(); },"project id cannot change while playing");
    check(app.context().load("slot")==11,"project id rollback");
    app.stop(); check(app.released()["liveFiles"]==0,"session teardown");
    app.stop(); app.tick(); app.realtime(.25);
    rejects([&]{ app.reset(); },"reset while stopped is diagnosed");
    rejects([&]{ app.inspect(); },"inspect while stopped is diagnosed");
    rejects([&]{ app.present(); },"present while stopped is diagnosed");
    app.start(); app.beginRecording();
    check(app.inspect()["paused"]==false && app.inspect()["performance"]["droppedSteps"]==0,
          "new session starts with fresh timing");
    app.stop(); app.start();
    rejects([&]{ app.recording(); },"independent restart does not append to old recording");
    app.stop(); check(app.released()["liveBytes"]==0,"repeated teardown");
}
void physicsTests() {
    Physics physics;
    World w; w.name="test";
    std::vector<Contact> contacts;
    auto& pilot=w.create("pilot"); auto& ball=pilot.body2d.emplace();
    ball.type="dynamic"; ball.shape="circle"; ball.velocity={120,0};
    auto& zone=w.create("zone"); zone.position.x=60; zone.body2d.emplace().sensor=true;
    auto& floor=w.create("floor"); floor.position.y=-.5f; floor.body3d.emplace().size={12,1,12};
    auto& hero=w.create("hero"); hero.position.y=3;
    auto& body=hero.body3d.emplace(); body.type="dynamic"; body.shape="capsule"; body.size={1,2,1};
    auto& trigger=w.create("ring"); trigger.position.y=2; trigger.body3d.emplace().sensor=true;
    physics.sync(w);
    check(physics.count()==5,"physics registrations");
    auto hit=physics.raycast({0,5,0},{0,-1,0},10);
    check(hit && hit->id=="hero" && std::abs(hit->distance-1)<.001f,"nearest shape");
    hit=physics.raycast({0,5,0},{0,-2,0},10,"hero");
    check(hit && hit->id=="floor" && std::abs(hit->distance-5)<.001f,"ray skips self and triggers");
    check(!physics.raycast({0,5,0},{},10),"zero ray");
    bool sensor2=false,sensor3=false,ground=false;
    for (int i=0;i<120;++i) {
        physics.step(w,contacts);
        for (const auto& c : contacts) {
            if (c.sensor && c.a=="pilot" && c.b=="zone") sensor2=true;
            if (c.sensor && c.a=="hero" && c.b=="ring") sensor3=true;
            if (!c.sensor && c.a=="floor" && c.b=="hero") ground=true;
        }
    }
    check(sensor2 && std::abs(pilot.position.x-240)<.01f,"Box2D sensor and units");
    check(sensor3,"3D overlap sensor");
    check(ground && std::abs(hero.position.y-1)<.06f,"3D gravity and surface");
    w.destroy("zone"); w.destroy("floor"); w.destroy("ring");
    physics.step(w,contacts);
    check(physics.count()==2 && contacts.empty(),"body removal");
    body.gravity=false; body.velocity={3,0,0}; hero.position.y=6;
    physics.step(w,contacts);
    check(std::abs(hero.position.x-.05f)<.01f && std::abs(hero.position.y-6)<.01f,"teleport and velocity");
    ball.velocity=Vec2(0);
    auto& moving=w.create("moving");
    moving.position.x=600;
    auto& sensor=moving.body2d.emplace();
    sensor.type="kinematic"; sensor.sensor=true;
    for (int i=0;i<180;++i) physics.step(w,contacts);
    moving.position=pilot.position;
    for (int i=0;i<3;++i) physics.step(w,contacts);
    check(contacts.size()==1 && contacts[0].sensor,"moving sensor reaches sleeping body");
    moving.position.x+=100;
    for (int i=0;i<3;++i) physics.step(w,contacts);
    check(contacts.empty(),"moving sensor leaves sleeping body");
}
void sleepingBodyTests() {
    Physics physics;
    World w;
    std::vector<Contact> contacts;
    auto step=[&](int frames=1){ for (int i=0;i<frames;++i) physics.step(w,contacts); };
    auto& sleeper=w.create("sleeper");
    auto& b=sleeper.body2d.emplace();
    b.type="dynamic"; b.gravityScale=0;
    sleeper.position={100,100,0};
    w.gravity2d={0,640};
    step(89); b.gravityScale=1; step(61);
    check(sleeper.position.y>400 && b.velocity.y>600,"gravityScale wakes sleeping body");
    w.gravity2d={0,0}; b.velocity=Vec2(0); sleeper.position={100,100,0}; step(90);
    w.gravity2d={0,-640}; step(10);
    check(sleeper.position.y<95 && b.velocity.y<0,"world gravity wakes affected body");
    w.gravity2d={0,0}; b.velocity=Vec2(0); sleeper.position={100,100,0}; step(90);
    auto& trigger=w.create("trigger");
    trigger.position=sleeper.position;
    auto& sensor=trigger.body2d.emplace(); sensor.sensor=true;
    auto detected=[&]{return contacts.size()==1 && contacts.front().sensor;};
    step(); check(detected(),"new static trigger finds sleeping body");
    step(90); sensor.offset={90,0}; step();
    check(contacts.empty(),"moved trigger clears sleeping contact");
    step(90); sensor.offset={0,0}; step(2);
    check(detected(),"returned trigger wakes new neighbours");
    step(90); sensor.size={100,100}; sensor.density=2; step();
    check(detected(),"rebuilt static trigger finds sleeping body");
    w.destroy("trigger"); step();
    check(contacts.empty() && physics.count()==1,"destroyed trigger clears contact");
    step(90); b.velocity={120,0}; step();
    check(sleeper.position.x>101,"runtime velocity wakes sleeping body");
    b.size.x=0;
    rejects([&]{step();},"zero runtime collider size");
    b.size.x=32; b.gravityScale=std::numeric_limits<float>::infinity();
    rejects([&]{step();},"infinite runtime gravity scale");
    b.gravityScale=0; sleeper.body3d.emplace();
    rejects([&]{step();},"runtime mixed dimensions");
    sleeper.body2d.reset(); sleeper.body3d->type="dynamic"; sleeper.body3d->gravity=false;
    step(); check(physics.count()==1,"dimension change removes 2D registration");
    sleeper.body3d->shape="capsule";
    rejects([&]{step();},"invalid runtime capsule dimensions");
    sleeper.body3d->shape="box"; sleeper.position={0,0,0}; sleeper.body3d->offset={2,0,0};
    step();
    auto ray=[&]{return physics.raycast({2,4,0},{0,-1,0},10);};
    auto hit=ray();
    check(hit && hit->id=="sleeper" && std::abs(hit->distance-3.5f)<.001f,"3D collider offset after replacement");
    sleeper.body3d->sensor=true; step();
    check(!ray(),"sensor change reflected in raycast");
    sleeper.body3d->sensor=false; sleeper.body3d->gravity=true; step(10);
    check(sleeper.position.y<-.1f && ray(),"3D gravity and solid restored");
    const auto bad=std::numeric_limits<float>::infinity();
    check(!physics.raycast({bad,0,0},{1,0,0},10) && !physics.raycast({0,0,0},{0,bad,0},10),
          "reject non-finite ray before backend");
}
void bodyReplacementTests() {
    Physics physics;
    World w;
    std::vector<Contact> contacts;
    auto& floor=w.create("floor");
    floor.position.y=32;
    floor.body2d.emplace().size={640,32};
    floor.body2d->friction=1;
    auto& old=w.create("roller");
    Body2D roller;
    roller.type="dynamic"; roller.shape="circle"; roller.lockRotation=false; roller.friction=1;
    old.body2d=roller;
    old.body2d->velocity={150,100};
    w.gravity2d={0,640};
    for (int i=0;i<12;++i) physics.step(w,contacts);
    check(std::abs(old.rotation.z)>1,"friction starts rotation");
    w.destroy("roller");
    auto& fresh=w.create("roller");
    fresh.body2d=roller; fresh.position.y=-160;
    physics.step(w,contacts);
    check(fresh.rotation.z==0 && contacts.empty(),"same ID cannot inherit angular velocity or contacts");
}
void interactionTests() {
    Input k; k.key("A",true); k.key("A",true);
    check(k.pressed("A") && k.held("A"),"first edge");
    k.endFrame(); k.key("A",true);
    check(!k.pressed("A") && k.held("A"),"repeat suppressed");
    k.key("A",false); k.button("LEFT",true); k.move({20,30}); k.move({10,9});
    check(k.released("A") && !k.held("A") && k.mousePressed() && k.delta==Vec2(10,9),"release / pointer");
    k.key("Q",true); k.key("Q",false);
    check(k.pressed("Q") && k.released("Q"),"short tap between ticks");
    k.endFrame();
    check(k.mouseHeld() && !k.mousePressed() && k.delta==Vec2(0),"surviving hold");
    k.clear(); check(!k.mouseHeld(),"focus loss");
    k.move({59,80}); k.button("RIGHT",true); k.move({17,95});
    k.button("LEFT",true); k.move({30,110}); k.button("RIGHT",false); k.move({39,128});
    check(k.drag("RIGHT")==Vec2(-29,30) && k.drag()==Vec2(22,33),"independent short and held drags");
    check(k.toJson()["drag"]["RIGHT"][0]==-29 && k.toJson()["buttons"]==Json::array({"LEFT"}),"observe drag");
    k.endFrame(); check(k.drag("RIGHT")==Vec2(0) && k.mouseHeld(),"consume drag once");
    k.clear();
    const Rect area{1,2,10,10};
    k.move({11,8}); k.button("LEFT",true); k.move({10,8}); k.button("LEFT",true);
    check(!k.mousePressedIn(area) && k.mouse==Vec2(10,8),"moving inside held does not click");
    k.button("LEFT",false); k.button("LEFT",true); k.button("LEFT",false);
    k.move({90,50}); k.button("RIGHT",true);
    check(k.mousePressedIn(area) && !k.mousePressedIn(area,"RIGHT") && !k.mouseHeld() &&
          k.mousePressedIn({11,8,1,1}) && k.toJson()["presses"].size()==3,
          "all distinct press edges survive in order including down/up");
    k.endFrame();
    check(!k.mousePressedIn(area) && !k.toJson().contains("presses"),"press positions consumed once");
    k.move({1,2}); k.button("LEFT",true); k.clear();
    check(!k.mousePressedIn(area) && !k.mousePressed(),"blur cancels pending press");
    for (const char* name:{"SHIFT","CTRL","ALT","ENTER"}) {
        for (int first:{1,2}) {
            k.physicalKey(name,first,true);
            k.physicalKey(name,first,true);
            check(k.pressed(name) && k.held(name),"first physical down");
            k.endFrame();
            k.physicalKey(name,3-first,true); k.physicalKey(name,first,false); k.physicalKey(name,first,false);
            check(k.held(name) && !k.released(name) && !k.pressed(name),"one physical source still held");
            k.physicalKey(name,3-first,false);
            check(!k.held(name) && k.released(name),"last physical release");
            k.physicalKey(name,first,true); k.clear(); k.physicalKey(name,first,false);
            check(!k.held(name) && !k.released(name),"late key-up after focus loss");
        }
    }
    UI ui; ui.bar({0,0,50,5},2,Color(1));
    check(ui.commands().size()==2 && ui.commands()[1].bounds.w==50,"clamp progress");
    ui.clear(); ui.button({20,30,80,40},"开始",18,false,Color(1));
    check(ui.commands().size()==2 && ui.commands()[1].content=="开始","UTF-8 layout");
    const Rect region=Rect{0,0,360,240}.inset(20,15);
    check(region.at({.5f,.5f})==Vec2(180,120),"inset center");
    const Rect button=region.anchor({1,1},{104,48},{-2,-3});
    check(button.x==234 && button.y==174 && button.contains({236,201}),"anchor to corner");
    check(region.column(2,3,10).x==240 && region.row(1,2,10).y==125,"grid layout");
    rejects([&]{ region.column(2,2); },"invalid column");
    rejects([&]{ region.row(1,3,140); },"invalid spacing");
    FixedClock clock; int steps=0;
    const auto tick = [&]{ ++steps; };
    for (int n=0;n<120;++n) clock.advance(1.0/120,tick);
    check(steps==60,"fixed rate");
    check(clock.advance(.5,tick)==8 && clock.dropped()==22,"bounded catch-up");
    check(clock.advance(-1,tick)==0,"negative time");
}
} // namespace

int main() {
    try {
        worldTests(); interactionTests(); physicsTests(); sleepingBodyTests(); bodyReplacementTests();
        assetTests(); runtimeTests();
        std::cout << Json{{"ok",true},{"checks",checks}}.dump() << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << Json{{"ok",false},{"check",checks},{"error",e.what()}}.dump() << '\n';
        return 1;
    }
}
