#include <ifscape/ifscape.hpp>
#include "core/timing.hpp"
#include "physics/physics.hpp"
#include <iostream>
#include <stdexcept>
using namespace ifscape;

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
    UI ui; ui.bar({0,0,50,5},2,Color(1));
    check(ui.commands().size()==2 && ui.commands()[1].bounds.w==50,"clamp progress");
    ui.clear(); ui.button({20,30,80,40},"开始",18,false,Color(1));
    check(ui.commands().size()==2 && ui.commands()[1].content=="开始","UTF-8 layout");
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
        worldTests(); interactionTests(); physicsTests();
        std::cout << Json{{"ok",true},{"checks",checks}}.dump() << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << Json{{"ok",false},{"check",checks},{"error",e.what()}}.dump() << '\n';
        return 1;
    }
}
