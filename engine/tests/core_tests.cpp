#include <ifscape/ifscape.hpp>
#include <ifscape/platform2d.hpp>
#include <ifscape/menu.hpp>
#include <ifscape/input_track.hpp>
#include <ifscape/motion3d.hpp>
#include <ifscape/animation3d.hpp>
#include <ifscape/motion_warp3d.hpp>
#include <ifscape/animation_graph3d.hpp>
#ifdef IFSCAPE_DEV
#include "playtest/motion.hpp"
#endif
#include <ifscape/collision3d.hpp>
#include <ifscape/character3d.hpp>
#include <ifscape/buoyancy3d.hpp>
#include <ifscape/footing3d.hpp>
#include <ifscape/reaction3d.hpp>
#include <ifscape/ragdoll3d.hpp>
#include <ifscape/contact_fit3d.hpp>
#include <ifscape/soundbank.hpp>
#include <ifscape/navigation3d.hpp>
#include <ifscape/sequence3d.hpp>
#include "core/timing.hpp"
#include "physics/articulation.hpp"
#include "physics/cloth/solver.hpp"
#include "physics/particle_contacts.hpp"
#include "animation/rig.hpp"
#include "animation/inertia3d.hpp"
#include "animation/spring.hpp"
#include "animation/rigid_grant.hpp"
#include "animation/rigid_rig.hpp"
#include "animation/root_motion.hpp"
#include "animation/motion_database.hpp"
#include "rendering/pose_pool.hpp"
#include "rendering/presentation.hpp"
#include "rendering/proximity.hpp"
#include "physics/physics.hpp"
#include "audio/audio.hpp"
#include "runtime/runtime.hpp"
#include "scene/components.hpp"
#include "platform/glfw_gamepads.hpp"
#include "core/hash.hpp"
#include "rendering/cluster.hpp"
#include <cmath>
#include <iostream>
#include <limits>
#include <numbers>
#include <stdexcept>
using namespace ifscape;

namespace ifscape {
namespace {
struct Fixture : Game {
    inline static int discarded=0;
    void start(Context& c) override {
        c.state["seeded"]=c.random();
        c.state["phase"]="start";
        if (c.config.contains("diagnostic")) {
            c.log(c.config.at("diagnostic").get<std::string>());
            c.warn("candidate");
            c.load("../invalid");
        }
        if (c.config.contains("particle")) {
            Particle p; p.texture=c.config.at("particle").get<std::string>();
            c.emit(p);
        }
        if (c.config.contains("tuning")) c.state["tuning"]=c.readJson(c.config.at("tuning").get<std::string>());
        if (c.config.contains("sound")) c.audio.play(c.config.at("sound").get<std::string>());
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
            c.warn("discarded stop");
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
#include "cell_stream_tests.hpp"
void arrivalTests() {
    const auto root=pathFromUtf8(TEST_OUTPUT)/"arrival";
    const auto cfg=Json::parse(R"({"id":"arrival","width":320,"height":180,"scene":"scenes/hall.json",
        "script":"assets/scripts/main.lua"})");
    writeJsonFile(root/"game.json",cfg);
    for (const auto* room:{"hall","spire"})
        writeJsonFile(root/"scenes"/(std::string(room)+".json"),{{"name",room},{"entities",Json::array()}});
    const std::string source=R"lua(
return {
  start=function(c)
    local a=c.arrival()
    c.state.start=a.gate or "home"
    a.gate="changed"
    assert(c.arrival().gate~="changed")
  end,
  update=function(c)
    if c.pressed("E") then
      local pack={gate="top", inventory={"bell","rose"}}
      c.scene("scenes/spire.json",pack)
      pack.inventory[1]="lost"
    end
    if c.pressed("R") then c.reset() end
  end
}
)lua";
    writeBytes(root/"assets/scripts/main.lua",Bytes(source.begin(),source.end()));
    Runtime app({root},{},true);
    app.start();
    check(app.context().arrival().empty() && app.context().state["start"]=="home","empty scene entry");
    app.context().input.key("E",true);
    app.tick();
    check(app.context().state["start"]=="top" && app.inspect()["arrival"]["inventory"][0]=="bell" &&
          app.context().frame==0,"Lua arrival snapshot precedes start");
    const auto first=app.context().arrival();
    app.beginRecording();
    check(app.recording()["arrival"]==first,"record the starting room data");
    app.context().input.key("R",true);
    app.tick();
    app.reset();
    const auto refreshed=app.control({{"op","reloadData"}});
    check(refreshed.at("ok")==true && app.context().arrival()==first,"retry and refresh keep entry");
    auto trace=app.recording();
    check(app.replay(trace,root).at("ok")==true && app.context().arrival()==first,"room entry replays");
    const auto reject=app.control({{"op","scene"},{"path","scenes/hall.json"},{"arrival",3}});
    check(reject.at("ok")==false && app.context().arrival()==first,"reject malformed transition atomically");
    auto& c=app.context();
    rejects([&]{c.scene("scenes/hall.json",{{"bad",std::numeric_limits<double>::infinity()}});},"nonfinite entry");
    auto deep=Json::object();
    for (int i=0;i<34;++i) deep={{"more",std::move(deep)}};
    rejects([&]{c.scene("scenes/hall.json",deep);},"deep entry");
    c.scene("scenes/spire.json");
    app.tick();
    check(app.context().arrival().empty() && app.context().state["start"]=="home","explicit scene clears arrival");
}
void scriptTests() {
    check(sha256("")=="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","empty digest");
    check(sha256("abc")=="ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad","short digest");
    check(sha256("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq")==
          "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1","digest padding");
    check(sha256(std::string(1000000,'a'))=="cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0",
          "long digest");
    const auto root=pathFromUtf8(TEST_OUTPUT)/"scripts";
    constexpr auto path="assets/scripts/main.lua";
    auto write=[&](std::string_view code) { writeBytes(root/path,Bytes(code.begin(),code.end())); };
    auto manifest=Json::parse(R"({"id":"test","width":320,"height":180,"scene":"scenes/main.json",
        "script":"assets/scripts/main.lua","config":{"nested":{"step":4},"step":3}})");
    manifest["config"]["walker"] = {{"feet", {1, 2, 3}}, {"velocity", {1, 0, 0}}};
    manifest["config"]["walkOptions"] = {{"speed", 3}, {"mask", 1}, {"turnWithSupport", true}, {"flatBase", true}};
    writeJsonFile(root/"game.json",manifest);
    writeJsonFile(root / "scenes/main.json", Json::parse(R"({"name":"duet","entities":[{"id":"player","sprite":{}},
        {"id":"ground","position":[0,-0.1,0],"body3d":{"size":[16,0.2,16]}}]})"));
    const std::string source = R"lua(
local draws=0
return {
 start=function(c)
    assert(c.state.phase=="start")
    assert(os==nil and debug==nil and io==nil and load==nil and math.random==nil)
    local order=""
    for k in pairs({b=true, a=true, [2]=true, [1]=true}) do order=order..k end
    c.state.order=order
    c.state.payload={empty=c.array(), array={true,c.null,3}, object={}}
    local actor=c.character3D(c.config.walker,{move={.5,0}},c.config.walkOptions)
    assert(actor.feet[1]>1 and actor.feet[2]<2 and c.config.walker.feet[1]==1)
    actor.feet[1]=6
    actor.custom={id=1,history={false,c.null}}
    local moved=c.character3D(actor)
    assert(moved.feet[1]>=6 and moved.feet[2]<actor.feet[2] and not moved.grounded)
    c.state.sensors=moved.sensors
    c.navBake3D("field",{cell=.25})
    local a={feet={-4,0,0},velocity={0,0,0}}
    local next=c.navSteer3D("field","a",a,{4,0,0},{speed=2},{{feet={-2,0,2}},c.config.walker})
    assert(next.status=="ready" and next.replanned and next.link=="" and next.move[1]>0)
    local same=c.navSteer3D("field","a",a,{4,0,0},nil,c.array())
    assert(not same.replanned and #same.target==3 and #same.move==2)
    local requests={
       {id="right",feet={-4,0,0},velocity={1,0,0},goal={4,0,0},speed=3},
       {id="left",feet={-2,0,0},velocity={-1,0,0},goal={-4,0,0},speed=2}
    }
    local batch=c.navSteer3D("field",requests)
    assert(#batch==2)
    for i,r in ipairs(requests) do
        local one=c.navSteer3D("field","individual"..i,r,r.goal,{speed=r.speed},{requests[3-i]})
        assert(batch[i].status==one.status and batch[i].replanned and batch[i].link==one.link)
        assert((3-2*i)*batch[i].move[1]>0 and math.abs(batch[i].move[2])>.025)
        assert(batch[i].move[1]^2+batch[i].move[2]^2<=1.0001)
        for j=1,3 do assert(batch[i].target[j]==one.target[j]) end
    end
    assert(batch[1].move[2]*batch[2].move[2]<0)
    assert(not c.navSteer3D("field",requests)[1].replanned)
    c.state.emptyAgents=c.navSteer3D("field",{})
 end,
 update=function(c)
    c.state.draws=draws
    c.state.menu=c.menu(c.state.menu,{{id="one",x=0,y=0,w=24,h=8,enabled=false},{id="two",x=0,y=10,w=24,h=8}})
    assert(c.state.menu.focus=="two")
    c.state.cpp=c.entity("player").position[1]
    c.set("player", {position={c.state.cpp+c.config.nested.step,2}})
    c.set("player",{flash=.75})
    assert(c.entity("player").flash==.75)
 end,
 afterPhysics=function(c) c.state.after=c.entity("player").position[1] end,
 draw=function(c) draws=draws+1; c.text("OK",1,2,3,"#ffffff") end
}
)lua";
    write(source);
    Runtime app({root},{},true);
    app.start();
    auto& c=app.context();
    check(c.scripted() && c.state["order"]=="12ab","mixed start and stable iteration");
    check(c.state["payload"]==Json::parse(R"({"empty":[],"array":[true,null,3],"object":{}})"),
          "lossless JSON");
    check(c.state["sensors"] == Json::array(), "typed character records preserve empty sensor arrays");
    check(c.state["emptyAgents"] == Json::array(), "an empty crowd returns an empty step array");
    check(app.inspect()["script"]["files"][path]==sha256(source),"exact script identity");
    c.input.key("A",true); app.tick();
    check(c.state["cpp"]==3 && c.state["after"]==7,"C++ and Lua callback order");
    {
        Assets assets({root});
        Script script(assets,path);
        script.call("draw",c);
        script.call("draw",c);
        script.call("update",c);
        check(c.state["draws"]==0 && c.ui.commands().size()==2,"draw closure isolation");
    }
    auto before=app.inspect();
    for (const auto invalid :
         {"c.state.bad={1,[3]=3}",
          "c.state.bad=0/0",
          "c.state.bad=string.char(255)",
          "c.config.nested.step=9",
          "c.state.bad={1,x=3}",
          "c.state.bad=c.state",
          "c.state.bad=require('other')",
          "c.set('player',{visible=false,unknown=7})",
          "c.character3D({feet={1,[3]=2,[4]=3}})",
          "c.character3D({feet={1,2,3,x=1}})",
          "c.character3D({feet={1,2,3},queued=1.5})",
          "c.character3D({feet={1,2,3},supportInstance=5})",
          "c.character3D({feet={1,2,3},supportInstance=9007199254740992,supportLocal={0,0,0},supportWorld={0,0,0}})",
          "c.character3D(c.config.walker,{move={1,0,0}})",
          "c.character3D(c.config.walker,nil,{mask=-1})",
          "c.character3D(c.config.walker,nil,{flatBase=1})",
          "c.character3D(c.config.walker,nil,{maxSpeed=4})",
          "c.character3D(c.config.walker,{jump=1})",
          "local a={feet={1,2,3}} a.x=a c.character3D(a)",
          "c.character3D({feet={1,2,3},metadata={1,name=2}})",
          "c.navBake3D('f') c.navSteer3D('f','a',c.config.walker,{1,0,2},nil,{[2]=c.config.walker})",
          "c.navBake3D('f') c.navSteer3D('f','a',c.config.walker,{1,0,2},nil,{{radius=.5}})",
          "c.navBake3D('f') c.navSteer3D('f','a',c.config.walker,{1,0,2},nil,{{feet={1,2,3},height=0/0}})",
          "c.navBake3D('f') c.navSteer3D('f','a',c.config.walker,{1,0,2},{typo=true})",
          "c.navBake3D('f') local r={id='a',feet={0,0,0},goal={1,0,0}} c.navSteer3D('f',{r,r})",
          "c.navBake3D('f') c.navSteer3D('f',{{id='a',feet={0,0,0}}})",
          "c.navBake3D('f') c.navSteer3D('f',{{id='a',feet={0,0,0},goal={1,0,2},speed=0}})",
          "c.navBake3D('f') c.navSteer3D('f',{},nil)"}) {
        write(std::string("return {update=function() end,start=function(c) ")+invalid+" end}");
        auto failed=app.control({{"op","reloadData"}});
        check(failed.at("ok")==false && Script::liveCount()==1,"invalid candidate rejected");
        const auto& held=failed.at("final");
        check(held.at("state")==before.at("state") && held.at("generation")==before.at("generation") &&
              held.at("resources").at("lua")==before.at("resources").at("lua"),"candidate rollback");
    }
    app.reset();
    check(app.context().state["order"]=="12ab","reset retains previous script bytes");
    write("return {update=function(c) c.state.new=true end}");
    check(app.control({{"op","reloadData"}}).at("ok")==true,"repaired script accepted");
    app.tick();
    check(app.context().state.at("new")==true,"fresh VM executes");
    write("return {update=function(c) c.state.delta=c.mouseDelta() c.state.lock=c.held('POINTER_LOCK') end}");
    check(app.control({{"op","reloadData"}}).at("ok")==true,"relative mouse script");
    auto& look = app.context();
    look.input.key("POINTER_LOCK", true);
    look.input.move({1, 6});
    look.input.move({-446, 41});
    app.tick();
    check(look.state.at("lock") && look.state.at("delta") == Json::array({-446, 41}), "unbounded Lua mouse delta");
    look.input.move({350, 700});
    look.input.clear();
    app.tick();
    check(!look.state.at("lock") && look.state.at("delta") == Json::array({0, 0}), "blur clears mouse delta");
    app.stop();
    check(Script::liveCount()==0 && Script::liveBytes()==0,"script teardown");
}
void motionTests() {
    Mesh actor;
    actor.nearFade = 1;
    const Mat4 root = Transform{{3,2,1}, {0,0,90}, {1,2,1}}.matrix();
    check(render::proximityFade(actor,root,{2,2,1}) == 1, "default near fade remains per fragment");
    actor.nearFadeHeight = 1;
    check(render::proximityFade(actor,root,{2,2,1}) == -1, "inside rotated actor");
    check(std::abs(render::proximityFade(actor,root,{1,2,1.75f})+.5f)<1.e-5f, "whole actor coverage");
    check(render::proximityFade(actor,root,{-1,2,1}) == 0, "above the scaled end of the actor");
    {
        actor.nearFadeNode = "Hip";
        animation::Rig rig;
        rig.parents = {-1};
        rig.nodeNames.emplace("Hip",0);
        animation::Pose pose;
        pose.matrices = {Transform{{0,.5f,-1.2f},{0,0,90},{1,1,1}}.matrix()};
        const auto fade = [&](Vec3 eye) { return render::proximityFade(actor,root,eye,rig,pose,"figure.glb"); };
        check(fade({2,2,1}) == 0, "proximity leaves the control capsule with the animated hip");
        check(fade({1,2,-.2f}) == -1, "the actor axis ignores the animated joint's roll");
        check(std::abs(fade({3,2,.55f}) + .5f) < 1.e-5f, "the fade segment is centred on the posed hip");
        actor.nearFadeNode = "unknown";
        rejects([&] { fade({0,0,0}); }, "missing proximity joint");
    }
    Ocean sea;
    sea.height=2.f; sea.waveHeight=.85f; sea.waveScale=.8f; sea.speed=.72f;
    const Vec2 xz{2.1f,-3.76f};
    for (float radius:{0.f,.25f,1.4f,5.f}) {
        const auto value=sea.sample(xz,7,radius);
        const auto height=[&](Vec2 p,double t){return sea.sample(p,t,radius).height;};
        constexpr float h=.002f;
        auto normal=glm::normalize(Vec3(height(xz-Vec2(h,0),7)-height(xz+Vec2(h,0),7),2*h,
                                        height(xz-Vec2(0,h),7)-height(xz+Vec2(0,h),7)));
        check(glm::length(normal-value.normal)<.001f,"ocean normal matches height gradient");
        const float velocity=(height(xz,7+h)-height(xz,7-h))/(2*h);
        check(std::abs(velocity-value.verticalSpeed)<.001f,"vertical wave speed matches animation");
    }
    check(sea.sample(xz,9,100).height==sea.height,"large footprints converge to sea level");
    rejects([&]{sea.sample(xz,0,-1);},"invalid ocean query");
    sea.pools.push_back({{2,3,-4},{2,1},.008f});
    check(sea.poolAt({3.99f,-4})==1 && sea.poolAt({2,-2.9f})==0,"elliptical local surface");
    const Vec2 splash{2,-4};
    sea.ripple(splash,3,.024f,1.5f);
    const auto rest=sea.sample(xz,5);
    for (const double t:{3.035,3.15,3.2,3.25}) {
        const auto hit=sea.sample(xz,t);
        constexpr float h=.0005f;
        const float dv=(sea.sample(xz,t+h).height-sea.sample(xz,t-h).height)/(2*h);
        const float dx=(sea.sample(xz+Vec2(h,0),t).height-sea.sample(xz-Vec2(h,0),t).height)/(2*h);
        check(hit.pool==1 && std::abs(hit.verticalSpeed-dv)<.002f,"ripple velocity");
        check(std::abs(dx+hit.normal.x/hit.normal.y)<.002f,"ripple normal");
    }
    for (int i=0;i<30;++i) sea.ripple(xz,5+.001*i);
    check(sea.ripples.size()==Ocean::maxRipples && sea.sample(xz,5).height==rest.height,"bounded wave history");
    rejects([&]{sea.ripple(xz,6,.025f,-1);},"invalid propagation");
    Ocean ponds;
    ponds.height=-3;
    ponds.pools={{{0,0,0},{3,3},0},{{0,1,0},{1,1},0}};
    ponds.ripple({0,0},0,.018f);
    ponds.waveHeight=0;
    check(ponds.poolAt({0,0})==2 && ponds.sample({1.1f,0},.8).height==0 &&
          ponds.sample({4,0},.8).height==-3,"pool impulses never leap a bank");
    check(ponds.sample({.2f,0},.15).height>1 && ponds.sample({.2f,0},1.6).height==1,
          "ripple crests subside to local surface");
    Environment breeze;
    rejects([&]{scene::patch(breeze,{{"windGust",2}});},"invalid wind variation");
    auto props=scene::snapshot(ponds);
    check(!props.contains("ripples") && props["pools"].size()==2,"only persistent water parameters serialize");
    props["pools"][1]["radii"]={1,0};
    rejects([&]{scene::patch(ponds,props);},"invalid pool size");
    scene::patch(ponds,{{"speed",.7f}});
    check(ponds.pools.size()==2 && !ponds.ripples.empty(),"lighting or rejected patch preserves waves");
    scene::patch(ponds,{{"pools",Json::array()}});
    check(ponds.pools.empty() && ponds.ripples.empty(),"replacing surfaces clears old impulses");
    FoliageTrail trail;
    for (int i=0;i<120;++i) trail.brush({i*.05f,0,0},{3,0,0},i/60.);
    std::array<Vec4,FoliageTrail::capacity*2> samples{};
    check(trail.sample(2,samples)==8 && trail.sample(3,samples)==0,"moving trail recoils and clears");
    trail={};
    for (int i=0;i<100;++i) trail.brush({2,0,1},{0,0,0},i/60.);
    check(trail.sample(1.66,samples)==1 && samples[1].z>.3f &&
          trail.sample(1.97,samples)==1 && samples[1].z<0, "one resting contact then a soft rebound");
    rejects([&]{trail.brush({}, {}, 0, 0);},"empty brush");
    Environment calm;
    calm.wind={0,0};
    const Vec3 stem{2.25f,0,1}, bud{2.25f,.72f,1};
    const Vec3 bent=trail.point(calm,stem,bud,1.66,.07f);
    check(bent.x>bud.x+.25f && bent.y<bud.y-.1f && bent.z==bud.z &&
          trail.point(calm,stem,stem,1.66,0)==stem,"a planted stem bends above its root");
    check(trail.point(calm,stem,bud,1.97,.07f).x<bud.x &&
          trail.point(calm,stem,bud,3,.07f)==bud,"plant target follows rebound then rests");
    calm.wind={1,0};
    check(trail.point(calm,stem,bud,3,.07f)!=bud,"local plant point follows the wind");
    rejects([&]{trail.point(calm,stem,bud,3,-1);},"negative plant sway");
    const auto line=Path3D::fromJson({{0,1,1},{0,1,-2},{0,1,-3},{0,1,-80}});
    check(std::abs(line.length()-81)<1.e-6 && std::abs(line.knot(2)-4)<1.e-6,"arc length of uneven knots");
    check(glm::length(line.at(34).point({2,3,4})-Vec3(2,4,-29))<1.e-5f,"local offsets and inversion");
    check(line.at(-10,true).position.z==11 && line.at(90).position.z==-80,"open path extensions");
    check(std::abs(line.closest({2,3,-4})-5)<1.e-5 && line.closest({2,3,-4},6,20)==6,"constrained projection");
    const Vec3 knots[]={{0,0,0},{0,5,0},{0,15,0},{12,17,-2},{14,19,-18},{10,0,-21},{0,-5,-5}};
    Path3D ring(knots,true);
    check(ring.size()==7 && ring.length()>65,"closed path length");
    for (size_t i=0;i<ring.size();++i)
        check(glm::length(ring.at(ring.knot(i)).position-knots[i])<.00001f,"interpolate each knot");
    const auto seam=ring.at(-.0001);
    check(glm::length(seam.up-ring.at(0).up)<.0001f,"seam twist corrected");
    auto prev=seam;
    for (double d=0;d<ring.length();d+=.124) {
        const auto f=ring.at(d);
        check(std::abs(glm::length(f.forward)-1)<.00001f && std::abs(glm::dot(f.up,f.forward))<.00001f &&
              glm::dot(prev.right,f.right)>.95f,"orthonormal frames through vertical section");
        if (d>0) check(std::abs(glm::length(f.position-prev.position)-.124f)<.0001f,"constant speed");
        check(std::abs(ring.closest(f.position)-d)<.001,"arc distance round trip");
        Transform t; t.rotation=f.rotation(23);
        check(glm::length(t.matrix()[1]-f.matrix(23)[1])<.001f,"entity orientation follows transported basis");
        prev=f;
    }
    rejects([]{ Path3D::fromJson({{1,2,3},{1,2,3}}); },"duplicate knots");
    rejects([]{ Path3D::fromJson({{0,0,0},{1,2,3},{0,0,0}}); },"ambiguous reversal");
    rejects([&]{ line.at(std::numeric_limits<double>::infinity()); },"nonfinite distance");
    Spring<Vec3> a,b;
    a.step({1,2,3},.25f,.25f);
    for (int i=0;i<15;++i) b.step({1,2,3},.25f);
    check(std::abs(a.value.x-.99f)<.0001f && glm::length(a.value-b.value)<.0001f,"analytic spring");
    Camera3D camera;
    const Vec2 size(1600,900);
    auto ray=cameraRay(camera,size*.5f,size);
    check(ray.origin==camera.eye && glm::dot(ray.direction,glm::normalize(camera.target-camera.eye))>.99999f,
          "perspective center ray");
    auto translated = camera;
    translated.eye.x = translated.target.x = 10000;
    const Vec2 offAxis = size * Vec2(.731f, .614f);
    check(glm::length(cameraRay(camera, offAxis, size).direction - cameraRay(translated, offAxis, size).direction) <
              1e-6f,
          "an offset of ten kilometres preserves a subpixel aim");
    camera.ortho=true;
    auto top=cameraRay(camera,{0,0},size), bottom=cameraRay(camera,size,size);
    check(top.origin.y>bottom.origin.y && top.direction==bottom.direction,"parallel orthographic rays");
    check(std::abs(camera.focusDistance()-camera.planeDepth(camera.target+Vec3(42,0,0)))<1.e-5f,
          "focus follows an axial plane, not a sphere");
    const auto keys=Json::parse(R"([
        {"at":0,"ease":"linear","camera3d":{"eye":[0,0,0],"target":[0,0,-1]},
         "environment":{"intensity":2,"direction":[0,1,0],"mistHeight":-4,"mistColor":"#000000"}},
        {"at":1,"ocean":{"height":1}},
        {"at":2,"ease":"hold","camera3d":{"target":[0,0,1]},
         "environment":{"intensity":8,"direction":[0,-1,0],"shadows":false,
                        "mistDensity":0.25,"mistHeight":6,"mistColor":"#ffffff","mistHalfHeight":2}},
        {"at":3,"environment":{"intensity":7},"ocean":{"height":3}}])");
    World scene; scene.name="sequence";
    Sequence3D movie(scene,keys);
    movie.sample(scene,1);
    scene.validate();
    check(scene.environment.intensity==5 && scene.environment.shadows &&
          std::abs(glm::length(scene.environment.direction)-1)<1.e-5f && scene.ocean->height==1,
          "separate component channels and opposite directions");
    const auto first=scene.toJson();
    check(scene.environment.mistDensity==.125f && scene.environment.mistHeight==1 &&
          scene.environment.mistHalfHeight==4 && scene.environment.mistColor.r==.5f,
          "height fog sequence interpolation");
    movie.sample(scene,2.75f);
    check(scene.environment.intensity==8 && !scene.environment.shadows && scene.ocean->height>2.8f,
          "step interpolation and inherited values");
    movie.sample(scene,1);
    check(first==scene.toJson(),"sequence sample independent of history");
    movie.sample(scene,100);
    check(scene.environment.intensity==7 && !scene.environment.shadows,"hold last value");
    Sequence3D weather(scene, Json::parse(R"([
        {"at":0,"environment":{"atmosphere":{"scale":18,"mie":3}}},
        {"at":2,"environment":{"atmosphere":{"mie":1,"seaLevel":10}}},
        {"at":3,"environment":{"atmosphere":false}}])"));
    weather.sample(scene, 1);
    const auto& air = scene.environment.atmosphere;
    check(air && air->scale == 18 && air->mie == 2 && air->seaLevel == 5, "atmosphere interpolates sparse keyframes");
    weather.sample(scene, 2.99f);
    check(air && air->mie == 1, "atmosphere switch holds previous settings");
    weather.sample(scene, 3);
    check(!air, "sequence leaves atmosphere at target key");
    auto bad=keys;
    bad[2]["at"]=.7;
    rejects([&]{Sequence3D wrong(scene,bad);},"unordered keys");
    bad=keys; bad[1]["ocean"]["sky"]=true;
    rejects([&]{Sequence3D wrong(scene,bad);},"unrecognized scene channel property");
    bad=keys; bad[0]["environment"]["shadowSoftness"]=1.1;
    rejects([&]{Sequence3D wrong(scene,bad);},"invalid shadow penumbra");
    for (const auto key:{"mistDensity","mistHalfHeight","mistSun"}) {
        bad=keys; bad[0]["environment"][key]=-1;
        rejects([&]{Sequence3D wrong(scene,bad);},"invalid height fog parameter");
    }
    for (auto key:{"aperture","focus"}) for (float value:{-1.f,1.1e6f}) {
        bad=keys; bad[0]["camera3d"][key]=value;
        rejects([&]{Sequence3D wrong(scene,bad);},"invalid lens setting");
    }
    for (auto ease:{"linear","smooth","spline"}) {
        World reel;
        Json lens=keys;
        lens[0]["ease"]=ease;
        lens[2]["camera3d"]["aperture"]=50;
        lens[2]["camera3d"]["focus"]=3;
        Sequence3D rack(reel,lens);
        rack.sample(reel,1);
        check(reel.camera3d.focus==2 && reel.camera3d.aperture==25,"interpolate target to explicit focus");
        rack.sample(reel,0);
        check(reel.camera3d.focus==0 && reel.camera3d.focusDistance()==1 && reel.camera3d.aperture==0,
              "restore pinhole lens");
    }
    // At an unevenly spaced through-key both velocity and angular velocity
    // must be continuous. The hold cut must not influence the incoming rail.
    auto fly=Json::parse(R"([
        {"at":0,"ease":"spline","camera3d":{"eye":[0,0,0],"target":[0,0,-2],"fov":39}},
        {"at":2,"ease":"spline","camera3d":{"eye":[3,2,0],"target":[4,2,-1],"fov":54}},
        {"at":2.7,"ease":"hold","camera3d":{"eye":[5,1,1],"target":[6,1,1],"fov":78}},
        {"at":4,"camera3d":{"eye":[61,42,13],"target":[61,42,14],"fov":24}}
    ])");
    Sequence3D track(scene,fly);
    auto pose=[&](float time){track.sample(scene,time);return scene.camera3d;};
    const auto l=pose(1.999f),k=pose(2),r=pose(2.001f);
    const auto norm=[](const Camera3D& c){return glm::normalize(c.target-c.eye);};
    check(glm::length(k.eye-l.eye)>.001f && glm::length(l.eye+r.eye-2.f*k.eye)<.00003f,
          "through-key position velocity");
    check(glm::length(norm(l)-norm(k))>.0002f && glm::length(norm(l)+norm(r)-2.f*norm(k))<.00002f,
          "through-key angular velocity");
    check(std::abs(l.fov+r.fov-2*k.fov)<.0002f && r.fov>k.fov,"through-key lens velocity");
    check(glm::length(pose(2.699f).eye-pose(3.99f).eye)<.0001f &&
          pose(4).eye.x==61,"camera cut holds without borrowing the next tangent");
    for (int i=0;i<=270;++i) {
        const auto view=pose(i/100.f);
        check(std::isfinite(view.target.x) && view.fov>=39 && view.fov<=78 &&
              std::abs(glm::dot(norm(view),view.up))<.00001f,"smooth camera frame and bounded lens");
    }
}
#include "layer_tests.hpp"
#include "linear_keys.hpp"
#include "clip_library.hpp"
#include "pose_tests.hpp"
#include "spring_tests.hpp"
#include "garment_tests.hpp"
#include "animation_graph_tests.hpp"
#include "model_nodes.hpp"
#include "morph_tests.hpp"
#include "cloth_tests.hpp"
#include "animation3d.hpp"
void socketTests() {
    animation3DTests();
    animationGraphTests();
    modelNodesTests();
    linearKeyTests();
    layerTests();
    constraintTests();
    springTests();
    garmentTests();
    morphTests();
    clothTests();
    const auto root=pathFromUtf8(TEST_OUTPUT)/"sockets";
    writeJsonFile(root/"game.json",Json::parse(R"({"id":"rig","width":320,"height":180,"scene":"scenes/main.json"})"));
    writeJsonFile(root/"scenes/main.json",Json::parse(R"({"name":"test","entities":[
      {"id":"root","position":[-1,3,1],"rotation":[0,90,0]},
      {"id":"actor","parent":"root","position":[1,0,0],"mesh":{"model":"assets/rig.gltf"}},
      {"id":"ledge","position":[-1,3.9,-1],"body3d":{"size":[2,0.2,2]}}]})"));
    // A tiny glTF, deliberately without geometry. The core is independent
    // of the graphics service, including animation and external buffers.
    writeJsonFile(root/"assets/rig.gltf",Json::parse(R"({
      "asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[0]}],
      "nodes":[{"translation":[1,0,0],"children":[1,2]},{"name":"tip","translation":[0,1,0]},
               {"name":"hip","translation":[0,0.9,0],"children":[3]},
               {"name":"knee","translation":[0,-0.42,0.09],"children":[4]},
               {"name":"boot","translation":[0,-0.467,-0.09]}],
      "buffers":[{"uri":"track.bin","byteLength":32}],"bufferViews":[
        {"buffer":0,"byteLength":8},{"buffer":0,"byteOffset":8,"byteLength":24}],
      "accessors":[{"bufferView":0,"componentType":5126,"count":2,"type":"SCALAR"},
        {"bufferView":1,"componentType":5126,"count":2,"type":"VEC3"}],
      "animations":[{"name":"wave","samplers":[{"input":0,"output":1}],
        "channels":[{"sampler":0,"target":{"node":1,"path":"translation"}}]}]})"));
    const float track[]={0,1,0,1,0,0,5,0};
    writeBytes(root/"assets/track.bin",{reinterpret_cast<const uint8_t*>(track),sizeof track});
    clipLibraryTests(root);
    Runtime app({root},{},true);
    app.start();
    auto& c=app.context();
    auto& actor=c.world.get("actor");
    const auto tip=[&]{return Vec3(c.socket("actor","tip")[3]);};
    check(glm::length(tip()-Vec3(-1,4,-1))<1.e-5f,"rig bind pose follows scene hierarchy");
    actor.mesh->crossFade("wave",1);
    actor.mesh->blendTime=.5f;
    actor.mesh->blendWeight=.25f;
    check(std::abs(tip().y-4.5f)<1.e-5f,"blend from bind pose");
    actor.mesh->blendWeight=.75f;
    check(std::abs(tip().y-5.5f)<1.e-5f,"pose invalidated by weight");
    actor.position.y=1;
    check(std::abs(tip().y-6.5f)<1.e-5f,"cached pose follows scene transforms");
    auto& overlay=actor.mesh->layers.emplace_back();
    overlay.animation="wave";
    overlay.root="tip";
    overlay.time=.75f;
    check(std::abs(tip().y-8.f)<1.e-5f,"pose invalidated by masked overlay");
    overlay.weight=.5f;
    check(std::abs(tip().y-7.25f)<1.e-5f,"layer weight invalidates attachment cache");
    actor.mesh->layers.clear();
    rejects([&]{ c.socket("actor","missing"); },"missing attachment");
    rejects([&]{ c.socket("root","tip"); },"non-mesh attachment");
    c.trail("left",tip(),Color(1),1,.04f);
    c.trail("left",tip(),Color(1),2,.04f);
    check(c.trails.at("left").size()==1 && c.trails.at("left")[0].width==2,"one sample per tick");
    rejects([&]{ c.trail("bad",tip(),Color(1),1,-1); },"invalid ribbon");
    c.ribbon("steel",tip(),tip()+Vec3(1,0,0),Color(0),Color(1),.04f,2);
    rejects([&]{ c.ribbon("bad",tip(),tip()+Vec3(11000),Color(0),Color(1)); },"ribbon span too large");
    c.frozen=true;
    app.tick(); app.tick(); app.tick();
    check(c.trails.at("left")[0].age==0 && c.worldTime==0,"frozen world halts effects");
    c.frozen=false;
    app.tick();
    check(app.inspect()["trails"]["left"]["width"]==2,"ribbon observation");
    check(app.inspect()["trails"]["steel"]["base"][1]==6.5f && c.trails.at("steel")[0].age==dt,
          "fixed-edge strip follows simulation time");
    c.trail("steel",tip(),Color(1),1,.02f);
    check(c.trails.at("steel").size()==1 && !c.trails.at("steel")[0].base,"strip mode change breaks the trail");
    app.tick(); app.tick();
    check(c.trails.empty() && c.worldTime>0,"expired ribbons release slots");
    const std::string lua = R"lua(
return {
  start=function(c)
    assert(c.path3D("road", {{0,2,0}, {0,2,-9}}) == 9)
    assert(math.abs(c.nearest3D("road",{1,2,-3})-3)<0.0001)
    local pose=c.along3D("road",2)
    assert(pose.forward[3]==-1 and pose.position[3]==-2 and pose.right[1]==1)
    local camera=c.camera3D({eye={0,3,6},target=pose.position,fov=65})
    assert(camera.fov==65 and c.cameraRay(160,90).direction[3]<-0.9)
    local ray=c.pointerRay3D(160,90)
    assert(ray.distance>0 and c.hitSphere3D(ray,pose.position,1)>0)
    assert(c.hitSphere3D(ray,{0,99,0},1)==nil and c.pointerRay3D(-1,1)==nil)
    assert(#c.mousePresses()==0)
    assert(c.raycast({0,3,6},{0,0,-1},100)==nil)
    local a={center={0,0,0},radius=.25}
    local b={center={2,0,0},radius=.25}
    assert(c.contact3D(a,b,b,a).fraction==.375)
    assert(c.contact3D(a,b,b).point[1]==1.75 and c.contact3D(a,a,b)==nil)
    assert(c.trace3D(a,b)==nil and #c.traceAll3D(a,b,{mode="sensors"})==0)
    assert(c.environment({bloom=0.25}).bloom==0.25 and c.ocean()==nil)
    local region={at={1,2,3},radius=2,resolution=512}
    local grid={at={0,1,2},spacing={.5,.5,.5},grid={4,4,4}}
    for i=1,2 do
        local e=c.environment({caustics=region,diffuseGI=grid})
        assert(e.caustics.resolution==512 and e.caustics.at[1]==1 and e.diffuseGI.grid[3]==4)
        local dark=c.environment({caustics=false,diffuseGI=false})
        assert(dark.caustics==nil and dark.diffuseGI==nil)
        local air=c.environment({atmosphere={scale=2,seaLevel=-5,mie=4}})
        assert(air.atmosphere.rayleigh==1 and air.atmosphere.scale==2 and air.atmosphere.seaLevel==-5 and air.atmosphere.mie==4)
        assert(c.environment({atmosphere=false}).atmosphere==nil)
    end
    assert(c.sequence3D("light", {{at=0,environment={exposure=0}}, {at=1,environment={exposure=2}}})==1)
    c.sample3D("light",0.5)
    assert(c.environment().exposure==1)
    assert(c.ocean({height=1.25,waveHeight=0}).height==1.25)
    local water=c.waterAt(30,-15,2)
    assert(water.height==1.25 and water.normal[2]==1 and water.verticalSpeed==0)
    local boat=c.buoyancy3D({mass=250,draft=.25},{center={30,-15},yaw=90})
    assert(boat.pool==0 and boat.pose[2]==1.25 and boat.rate[2]==0)
    boat=c.buoyancy3D({mass=250,draft=.25},{center={30,-15},yaw=90,from=boat,nextStep=true,
        loads={{at={30,-15.6},mass=50,impulse=100}}})
    assert(boat.rate[2]<-.39 and boat.pose[2]<1.25 and boat.pose[3]<0 and #boat.rotation==3)
    assert(c.ocean({pools={{center={1,2,3},radii={1,2},waveHeight=0}}}).pools[1].center[2]==2)
    assert(c.waterAt(1,3).pool==1 and c.waterAt(1,3).height==2 and c.waterAt(3,3).pool==0)
    assert(c.ripple3D(1,3,.015,1.6))
    assert(c.waterAt(1,3).pool==1)
    c.environment({wind={1,0},windGust=0})
    assert(c.windAt(0,0)[1]==1 and c.windAt(0,0)[3]==0)
    c.environment({windGust=1})
    assert(c.windAt(2,0)[1]~=c.windAt(0,0)[1])
    c.brush3D({1,0,3},{2,0,0},.9,.3)
    local bud = c.plantPoint3D({1.2,0,3},{1.2,.8,3},.04)
    assert(bud[1]>1.3 and bud[2]<.8)
    assert(c.ocean(false)==nil and c.waterAt(0,0)==nil)
    assert(c.buoyancy3D({},{center={1,0}})==nil)
    assert(not c.ripple3D(1,3))
    assert(c.light3D("actor",{intensity=52,color="#bbddff"}).intensity==52)
    local p=c.probe3D("actor",{map="assets/sunset.ibl",size={12,4,6},priority=2})
    assert(p.size[1]==12 and p.projected and p.priority==2)
    assert(c.probe3D("actor",{fade=0.25}).map==p.map and c.probe3D("actor",false)==nil)
    local d=c.decal3D("actor",{texture="assets/seal.png",mask=258,paint=.75})
    assert(d.mask==258 and d.priority==0 and d.paint==.75)
    assert(c.decal3D("actor",{emissive=3}).texture==d.texture)
    assert(c.decal3D("actor").emissive==3 and c.decal3D("actor",false)==nil)
    local fog=c.particles3D("actor","feathers",{rate=74000,life=2,velocity={0,-1,0},seed=4,prewarm=true})
    assert(fog.rate==74000 and fog.life==2 and fog.velocity[2]==-1 and fog.seed==4 and fog.prewarm)
    assert(c.particles3D("actor","feathers",{glow=3}).seed==4)
    assert(c.particles3D("actor","feathers").glow==3 and c.particles3D("actor","feathers",false)==nil)
    assert(c.particles3D("actor","feathers")==nil)
    assert(c.environment({ibl=p.map,iblRotation=90,iblIntensity=2,iblBackground=1}).ibl==p.map)
    c.environment({ibl=""})
    assert(c.material3D("actor","cloth")==nil)
    c.material3D("actor","cloth",{color="#eeddcc",pin=true,sway=0.25,scroll={0,-0.5},visible=false})
    local cloth=c.material3D("actor","cloth",{emission={1.5,0,0}})
    assert(cloth.visible==false and c.material3D("actor","cloth",{visible=true}).visible)
    assert(cloth.pin and cloth.sway==0.25 and cloth.scroll[2]==-0.5 and cloth.emission[1]==1.5)
    c.material3D("actor","*", {metallic=1})
    c.material3D("actor","*", false)
    assert(c.material3D("actor","*")==nil and c.material3D("actor","cloth").pin)
    c.animate("actor","wave",{time=0.25,speed=0})
    assert(c.entity("actor").time==0.25)
    assert(c.layer3D("actor",1)==nil)
    local goal=c.worldPoint("actor",{1,2,3})
    local target=c.localPoint("actor",goal)
    assert(math.abs(target[1]-1)<1.e-5 and math.abs(target[3]-3)<1.e-5)
    assert(c.constraint3D("actor",1)==nil)
    local aim=c.constraint3D("actor",1,{node="tip",target={1,9,0}})
    assert(aim.type=="aim" and c.socket("actor","tip").z[2]>.9999)
    c.constraint3D("actor",1,{weight=.5})
    assert(c.entity("actor").constraints[1].weight==.5)
    c.constraint3D("actor",1,false)
    assert(c.constraint3D("actor",1)==nil)
    local sole={hip="hip",knee="knee",ankle="boot",stride={from={-1,-1},to={-1,-2},swing=0}}
    local ground=c.footing3D("actor",{sole},{drop=0})
    assert(ground.drop==0 and #ground.constraints==1 and c.constraint3D("actor",1)==nil)
    assert(ground.constraints[1].root=="hip" and ground.constraints[1].joint=="knee")
    assert(c.footContact3D("actor",sole)==nil)
    c.constraint3D("actor",1,ground.constraints[1])
    assert(math.abs(c.socket("actor","boot").position[2]-4.08)<.0001)
    local step=c.footContact3D("actor",sole)
    assert(step.id=="ledge" and step.probe=="ball" and math.abs(step.gap)<.0001)
    assert(step.normal[2]>.99 and math.abs(step.point[2]-4)<.0001 and math.abs(step.localPoint[2]-.1)<.0001)
    -- Deliberately span the entire ledge. Only the inner edge of the ball hits.
    local wide={ankle="boot",ball={3,-.08,.13},heel={0,1,0},tip={0,1,0},halfWidth=3}
    assert(c.footContact3D("actor",wide)==nil)
    local patch=c.footContact3D("actor",wide,{edges=true})
    assert(patch.id==step.id and patch.probe==step.probe and math.abs(patch.gap)<.0001)
    assert(math.abs(patch.point[1]-step.point[1])<.0001)
    assert(c.footContact3D("actor",sole,{mask=2})==nil)
    assert(c.footContact3D("actor",{ankle="boot",ball={0,.1,0}}).probe=="heel")
    assert(c.footContact3D("actor",{ankle="boot",ball={0,-.1,0},heel={0,.2,0}}).probe=="tip")
    c.constraint3D("actor",1,false)
    assert(ground.locks==nil)
    sole.plant=1
    local held=c.footing3D("actor",{sole})
    assert(not held.locks.boot.heel)
    local roll=c.footing3D("actor",{sole},{nearPlant=1})
    assert(#roll.locks.boot.heel==2)
    roll=c.footing3D("actor",{sole},{locks=roll.locks,nearPlant=1})
    assert(#roll.locks.boot.heel==2)
    local p=held.locks.boot.position
    p[1]=p[1]-.01
    local placed=c.footing3D("actor",{sole},{locks=held.locks,lockSpeed=1.2})
    assert(math.abs(placed.locks.boot.position[1]-p[1])<.00001 and #placed.constraints==1)
    sole.plant=0
    assert(c.footing3D("actor",{sole},{locks=placed.locks}).locks==nil)
    local overlay=c.layer3D("actor",1,{animation="wave",root="tip",time=.5,loop=false})
    assert(overlay.weight==1 and not overlay.loop and overlay.time==.5)
    assert(c.socket("actor","tip").position[2]==7)
    assert(c.layer3D("actor",1,{weight=.5}).time==.5)
    assert(c.entity("actor").layers[1].root=="tip")
    assert(c.socket("actor","tip").position[2]==6.5)
    c.layer3D("actor",1,false)
    assert(c.layer3D("actor",1)==nil)
    c.emit({in3D=true,position=pose.position,size=0.25,glow=4,stretch=0.2})
    c.emit({in3D=true,model="@cube",velocity={8,0,0},drag=2,aspect={1,3,2},
            angles={-10,0,0},angularVelocity={60,0,0},size=0.5})
  end,
  update=function(c)
    local p=c.socket("actor","tip")
    c.trail("wing",p.position,"#ffcc11",0.03)
    c.ribbon("edge",{0,1,0},p.position,"#26afff00","#bdfffe",.2,3)
    c.state.y=p.position[2]
  end
}
)lua";
    constexpr auto file="assets/scripts/motion.lua";
    writeBytes(root/file,Bytes(lua.begin(),lua.end()));
    Assets assets({root});
    Script script(assets,file);
    script.call("start",c);
    script.call("update",c);
    check(std::abs(c.state.at("y").get<float>()-6)<1.e-5f && c.trails.contains("wing") &&
          c.trails.at("edge").back().base==Vec3(0,1,0) && c.trails.at("edge").back().baseColor.a==0 &&
          c.particles.size()==2 && c.particles.front().glow==4 && actor.light->intensity==52,
          "Lua path, camera, light, animation and effects");
    auto& shard=c.particles.back();
    shard.advance(.5f);
    check(shard.model=="@cube" && shard.angles.x==20 && shard.aspect.y==3 &&
          std::abs(shard.position.x-4*std::exp(-1.f))<.00001f,"rotating mesh particle with drag");
    c.particles.pop_back();
    for (const auto bad : {"c.layer3D('actor',3,{animation='wave'})",
                           "c.layer3D('actor',1,{animation='wave',weight=2})",
                           "c.camera3D({eye={0,2,-2}})",
                           "c.camera3D(nil,nil,{center={1,2,3}})",
                           "c.camera3D({fov=49},nil,{center={1,2,3},radius=0})",
                           "c.camera3D({fov=49},nil,{center={1,2,3},height=-1})",
                           "c.camera3D({fov=49},nil,{center={1,2,3},feather=0})",
                           "c.camera3D({fov=49},nil,{center={1,2,3},other=2})",
                           "c.environment({blom=2})",
                           "c.environment({caustics={at={1,2,3},radius=2,resolution=400}})",
                           "c.environment({caustics={at={0,0,0},radius=0}})",
                           "c.environment({atmosphere={scale=0}})",
                           "c.environment({atmosphere={anisotropy=1}})",
                           "c.environment({atmosphere={aerosols=3}})",
                           "c.footing3D('actor',{})",
                           "c.buoyancy3D({width=3},{center={0,0}})",
                           "c.buoyancy3D({},{center={0,0,0}})",
                           "c.buoyancy3D({},{center={0,0},loads={{at={0,0},moment=2}}})",
                           "c.buoyancy3D({},{center={0,0},from={pose={1,2,3}}})",
                           "c.footContact3D('actor',{ankle='boot'},{mask=0})",
                           "c.footContact3D('actor',{ankle='boot'},{below=-1})",
                           "c.footContact3D('actor',{ankle='boot'},{slope=90})",
                           "c.footContact3D('actor',{ankle='boot',halfWidth=-0.1},{edges=true})",
                           "c.footContact3D('actor',{ankle='boot'},{sloep=45})",
                           "c.footing3D('actor',{{hip='hip',knee='knee',ankle='boot'}},{slop=4})",
                           "c.footing3D('actor',{{hip='hip',knee='knee',ankle='boot',plant=-1}})",
                           "c.footing3D('actor',{{hip='hip',knee='knee',ankle='boot'}},{locks={boot={shift={0,0}}}})",
                           "c.environment({shadowCascades=1.2})",
                           "c.ocean({waveScale=-1})",
                           "c.light3D('actor',{cone=150})",
                           "c.decal3D('actor',{normalMap='../x.png'})",
                           "c.decal3D('actor',{mask=65536})",
                           "c.decal3D('actor',{metallic=-.5})",
                           "c.decal3D('actor',{angle=0})",
                           "c.particles3D('actor','smoke',{life=0})",
                           "c.particles3D('actor','smoke',{texture='../bad.png'})",
                           "c.particles3D('actor','smoke',{rate=920000,life=2})",
                           "c.particles3D('actor','smoke',{columns=3})",
                           "c.particles3D('actor','smoke',{box={1,1,-1}})",
                           "c.animate('actor','wave',{weight=5})",
                           "c.probe3D('actor',{map='assets/../secret.ibl'})",
                           "c.probe3D('actor',{map='assets/x.ibl',size={1,0,3}})",
                           "c.environment({ibl='assets/x.hdr'})",
                           "c.environment({iblBackground=2})",
                           "c.material3D('actor','cloth',{sway=1,orm='../escape.png'})",
                           "c.material3D('actor','cloth',{sway=1,transmission=2})",
                           "c.material3D('actor','cloth',{sway=1,emission={-1,0,2}})",
                           "c.material3D('actor','cloth',{swya=1})",
                           "c.environment({moon=2})",
                           "c.emit({texture='../escape.png'})",
                           "c.emit({life=-1})",
                           "c.emit({drag=-2})",
                           "c.emit({softDistance=1})",
                           "c.emit({in3D=true,softDistance=-.2})",
                           "c.emit({in3D=true,model='@cube',softDistance=.1})",
                           "c.emit({in3D=true,columns=2})",
                           "c.emit({in3D=true,texture='a.png',columns=2,frames=3})",
                           "c.emit({in3D=true,texture='a.png',rows=257})",
                           "c.emit({in3D=true,texture='a.png',frameRate=-1})",
                           "c.emit({model='@sphere'})",
                           "c.emit({in3D=true,model='../escape.glb'})",
                           "c.emit({in3D=true,model='@cube',aspect={1,0,1}})"}) {
        const auto code=std::string("return {update=function(c) ")+bad+" end}";
        writeBytes(root/file,Bytes(code.begin(),code.end()));
        Assets files({root});
        Script invalid(files,file);
        rejects([&]{invalid.call("update",c);},"invalid script component rejected");
    }
    check(!c.world.ocean && c.world.camera3d.eye==Vec3(0,3,6) && c.particles.size()==1 && actor.light->cone==0,
          "failed component patches are atomic");
    check(actor.mesh->materials.size()==1 && actor.mesh->materials.at("cloth").sway==.25f,
          "failed material patches preserve earlier settings");
    app.stop();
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
    auto highlighted=source;
    highlighted["entities"][1]["sprite"]["flash"]=.75;
    auto lit=World::fromJson(highlighted);
    check(World::fromJson(lit.toJson()).get("bud").sprite->flash==.75f,"sprite flash round trip");
    highlighted["entities"][1]["sprite"]["flash"]=2;
    rejects([&]{ World::fromJson(highlighted); },"out of range flash");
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
    mesh.crossFade("run",1,true,2);
    mesh.advance(.25f);
    check(mesh.time==.25f && mesh.blendWeight==.25f && mesh.blendTime==.5f,"independent clip clocks");
    mesh.crossFade("idle",.5f,false,1);
    check(mesh.time==.5f && mesh.blendTime==.25f && mesh.blendWeight==.75f,"reverse without snapping");
    mesh.advance(.125f);
    check(mesh.animation=="idle" && mesh.time==.375f && !mesh.loop && mesh.blendAnimation.empty(),
          "promote incoming pose");
    rejects([&]{ mesh.crossFade("invalid",-1); },"negative crossfade");
    auto outdoor = Json::parse(R"({
      "name":"coast","environment":{"shadowCascades":3,"bloom":0.23,"clouds":0.46,"haze":1.1},
      "ocean":{"height":4.8,"foam":"#effafe","reflection":0.65},
      "entities":[{"id":"pier","light":{"softness":0.5,"cone":38,"shadows":true,
        "cookie":"assets/leaf.png","scatter":0.02,"priority":3,"sourceRadius":0.08},
        "mesh":{"model":"@cube","lodModel":"@sphere","lodDistance":19,"cullDistance":55}}]})");
    const auto scene=World::fromJson(outdoor);
    auto field = outdoor;
    auto& placement = field["entities"][0]["mesh"];
    placement["instances"] = "assets/trees.instances";
    const auto grove = World::fromJson(field);
    check(grove.get("pier").mesh->instances == "assets/trees.instances" &&
              World::fromJson(grove.toJson()).toJson() == grove.toJson(),
          "placement round trip");
    for (const auto& invalid : Json::parse(R"([
        {"instances":"assets/../field.instances"}, {"instances":"assets/grass.bin"},
        {"instances":true}, {"color":"#fffffff0"}, {"materials":{"*":{"color":"#fffffff0"}}},
        {"animation":"walk"}, {"occluders":[{"radius":1}]}
    ])")) {
        auto bad = field;
        bad["entities"][0]["mesh"].update(invalid);
        rejects([&] { World::fromJson(bad); }, "invalid placement stream");
    }
    placement["model"] = "assets/tree.glb";
    field["entities"][0]["body3d"] = {{"shape", "mesh"}};
    rejects([&] { World::fromJson(field); }, "implicit collider for a placement field");
    field["entities"][0]["body3d"]["model"] = "assets/trunks.glb";
    check(World::fromJson(field).get("pier").body3d->model == "assets/trunks.glb", "explicit placement proxy");
    auto studio=outdoor;
    auto& capsules=studio["entities"][0]["mesh"]["occluders"];
    capsules=Json::parse(R"([{"a":[0,1,0],"nodeB":"chest","radius":0.25}])");
    const auto indoor=World::fromJson(studio);
    const auto& indirect=indoor.get("pier").mesh->occluders.at(0);
    check(indirect.a==Vec3(0,1,0) && indirect.radius==.25f && indirect.nodeB=="chest" &&
          indoor.toJson()==World::fromJson(indoor.toJson()).toJson(),"indirect shadow attachments");
    for (auto bad:Json::parse(R"([[{"radius":0}],[{"strength":2}],[{"nodeA":7}],[{"b":[1,2]}],{}])")) {
        capsules=bad;
        rejects([&]{ World::fromJson(studio); },"invalid indirect shadow capsule");
    }
    const auto& spot=*scene.get("pier").light;
    auto lamp = outdoor;
    lamp["entities"][0]["light"] = {{"shadows", true}};
    lamp["environment"]["pointShadowLimit"] = 8;
    const auto torch = World::fromJson(lamp);
    check(torch.environment.pointShadowLimit == 8 && torch.get("pier").light->shadows &&
              torch.get("pier").light->cone == 0 && World::fromJson(torch.toJson()).toJson() == torch.toJson(),
          "point shadow round trip");
    for (const auto& bad : Json::parse("[-1,9,2.5,true]")) {
        lamp["environment"]["pointShadowLimit"] = bad;
        rejects([&] { World::fromJson(lamp); }, "invalid point shadow limit");
    }
    check(spot.shadows && spot.cookie == "assets/leaf.png" && spot.scatter == .02f && spot.priority == 3 &&
              spot.sourceRadius == .08f,
          "projected spotlight parameters");
    for (const auto& patch : Json::parse(R"([{"cone":0},{"cookie":"assets/../leaf.png"},
                                          {"cookie":"assets/leaf.png.json"},{"cookie":"assets/leaf"},
                                          {"priority":40000},{"scatter":-1},{"range":0.001},{"sourceRadius":-0.1}])")
                                 .get<std::vector<Json>>()) {
        auto invalid=outdoor;
        invalid["entities"][0]["light"].update(patch);
        rejects([&]{ World::fromJson(invalid); },"invalid light projection");
    }
    check(scene.ocean->height==4.8f && scene.environment.shadowCascades==3 &&
          scene.get("pier").light->cone==38 && scene.get("pier").mesh->lodDistance==19 &&
          World::fromJson(scene.toJson()).toJson()==scene.toJson(),"outdoor scene round trip");
    for (auto path:{"/environment/shadowCascades","/ocean/reflection","/entities/0/mesh/cullDistance",
                    "/entities/0/light/softness"}) {
        auto bad=outdoor; bad[Json::json_pointer(path)]=4;
        rejects([&]{ World::fromJson(bad); },path);
    }
}
// 48 kHz mono PCM, four samples with alternating polarities.
const Bytes sound = {'R','I','F','F',44,0,0,0,'W','A','V','E','f','m','t',' ',16,0,0,0,
    1,0,1,0,128,187,0,0,0,119,1,0,2,0,16,0,'d','a','t','a',8,0,0,0,0,64,0,192,0,64,0,192};
void effectRateTests(Assets& assets,const fs::path& folder) {
    constexpr int frames=4800;
    auto tone=[&](const std::string& file,double frequency) {
        Bytes wave(sound.begin(),sound.begin()+44);
        auto word=[&](int pos,unsigned value) {
            for (int i=0;i<4;++i) wave[pos+i]=uint8_t(value>>(8*i));
        };
        word(4,36+2*frames); word(40,2*frames);
        for (int i=0;i<frames;++i) {
            const uint16_t sample=int16_t(8192*std::sin(i*2*std::numbers::pi*frequency/Sound::rate));
            wave.push_back(uint8_t(sample)); wave.push_back(uint8_t(sample>>8));
        }
        writeBytes(folder/file,wave);
    };
    tone("tone.wav",480);
    tone("high.wav",18000);
    Sound audio(assets);
    Audio& api=audio;
    for (const float speed:{.25f,.5f,1.5f,4.f}) {
        api.play("tone.wav",1,-1,speed);
        const size_t count=size_t(frames/speed);
        std::vector<float> pcm((count+16)*2);
        // Non-aligned callback boundaries must retain the fractional position.
        audio.mix(pcm.data(),73);
        audio.mix(pcm.data()+146,count+16-73);
        double error=0;
        for (size_t i=64;i<count-64;++i) {
            error=std::max(error,std::abs(pcm[2*i]-.25*std::sin(2*std::numbers::pi*speed*double(i)/100)));
            check(pcm[2*i+1]==0,"preserve effect pan");
        }
        check(error<.002 && std::abs(pcm[2*count-2])>.0001f,"pitched tone frequency and duration");
        for (size_t i=2*count;i<pcm.size();++i) check(pcm[i]==0,"pitched voice retired exactly");
    }
    api.play("high.wav",1,0,2);
    std::vector<float> pcm(frames);
    audio.mix(pcm.data(),frames/2);
    for (int i=64;i<frames-64;++i) check(std::abs(pcm[i])<.01f,"attenuate frequencies above new Nyquist");
    for (const float speed:{.24f,4.1f,std::numeric_limits<float>::quiet_NaN()})
        rejects([&]{api.play("tone.wav",1,0,speed);},"invalid playback rate");
    check(audio.stats()["clips"]==2 && audio.stats()["requests"]==5,"rate variants share one decoded clip");

    Sound cues(assets);
    Context ctx(cues);
    rejects([&]{ctx.playOnce("","tone.wav");},"empty sound group");
    rejects([&]{ctx.playOnce(std::string(257,'x'),"tone.wav");},"oversize group");
    rejects([&]{ctx.playOnce("impact","tone.wav",1,0,5);},"failed cue should not reserve group");
    check(ctx.playOnce("impact","tone.wav",1,.5f) &&
          !ctx.playOnce("impact","high.wav") && ctx.playOnce("other","tone.wav",1,.5f),
          "first valid cue wins in each group");
    for (int i=0;i<4;++i) cues.play("tone.wav",1,.5f);
    cues.mix(pcm.data(),100);
    const auto report=cues.stats();
    size_t clipped=0;
    for (int i=0;i<100;++i) {
        const float x=6*float(int16_t(8192*std::sin(i*2*std::numbers::pi/100)))/32768.f;
        clipped+=std::abs(x)>1;
        check(std::abs(pcm[2*i]-x*.5f)<.001f &&
              std::abs(pcm[2*i+1]-std::clamp(x,-1.f,1.f))<.001f,"stereo balance and clipping");
    }
    check(report["requests"]==6 && report["signalPeak"]==1 && report["clippedSamples"]==clipped &&
          report["channelPeaks"]==Json::array({.75,1.5}),"count raw per-channel peaks before clipping");

    // A seek must preserve the exact resampling phase and ongoing envelopes,
    // without letting the skipped signal contribute to the monitored peak.
    Sound reference(assets),seek(assets);
    for (auto* track:{&reference,&seek}) {
        track->music("tone.wav",.3f,true);
        track->play("tone.wav",.5f,-.75f,.413f);
        track->play("tone.wav",.6f,.2f,1.7f);
        for (int step=0;step<8;++step) {
            if (step==4) track->music("high.wav",.25f,true,.2f);
            if (step==6) track->play("high.wav",.25f,1);
            if (track==&seek) track->skipReplayTick();
            else track->mix(pcm.data(),Sound::rate/60);
        }
    }
    const Json voices=seek.replayVoices();
    check(voices.size()==4 && voices[0]["kind"]=="music" && voices[0]["rampFrames"]==6400 &&
          voices[1]["kind"]=="tail" && voices[1]["sourceFrame"]==1600 &&
          voices[2]["kind"]=="play" && voices[3]["sourceFrame"]==1600,"fast prefix retains only active voices");
    check(seek.stats()["mixedFrames"]==0 && seek.stats()["signalPeak"]==0,"prefix contributes no peaks");
    std::vector<float> actual(4000*2),expected(actual.size());
    seek.mix(actual.data(),actual.size()/2);
    reference.mix(expected.data(),expected.size()/2);
    for (size_t i=0;i<actual.size();++i)
        check(std::abs(actual[i]-expected[i])<1e-6f,"silent seek and sequential mix must agree");
}
#include "audio_loops.hpp"
#include "audio_streams.hpp"
#include "audio_rooms.hpp"
#include "audio_headphones.hpp"
#include "acoustic_scenes.hpp"
#include "prefabs.hpp"
#include "soundbank.hpp"
#include "gamepads.hpp"
#include "collision3d.hpp"
#include "mesh3d.hpp"
#include "dynamics3d.hpp"
#include "joints3d.hpp"
#include "character3d.hpp"
#include "buoyancy3d.hpp"
#include "footing3d.hpp"
#include "navigation3d.hpp"
#include "cluster.hpp"
void assetTests() {
    const fs::path folder = pathFromUtf8(TEST_OUTPUT);
    const auto before = Assets::liveBytes();
    {
        Assets assets({folder});
        const Bytes same{0, 6, 0, 2, 1}, changed{0, 6, 0, 2, 2};
        writeBytes(folder / "one.bin", same);
        writeBytes(folder / "two.bin", same);
        writeBytes(folder / "other.bin", changed);
        const auto first = assets.source("one.bin");
        {
            Assets::Trial trial(assets);
            const auto alias = assets.source("two.bin");
            check(alias.identity == first.identity && &first.data == &alias.data, "same contents share bytes");
            check(assets.source("other.bin").identity != first.identity, "equal length does not imply equal contents");
            check(assets.stats()["blobs"] == 2 && assets.stats()["bytes"] == 15 && Assets::liveBytes() == before + 10,
                  "logical versus physical asset sizes");
        }
        check(assets.count() == 1 && &assets.bytes("one.bin") == &first.data && Assets::liveBytes() == before + 5,
              "rollback alias");
        {
            Assets::Trial trial(assets);
            assets.bytes("two.bin");
            trial.commit(true);
        }
        check(assets.count() == 1 && assets.source("two.bin").identity == first.identity &&
                  Assets::liveBytes() == before + 5,
              "alias survives release of first name");
        Json report;
        writeBytes(folder / "two.bin", changed);
        check(!assets.unchanged(report) && report["changedFile"] == "two.bin", "check every logical path");
        assets.clear();
        check(assets.source("two.bin").identity != first.identity, "never recycle a stale identity");
    }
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

        writeBytes(folder/"ping.wav",sound);
        effectRateTests(assets,folder);
        audioLoopTests(assets,folder);
        audioStreamTests(assets,folder);
        audioRoomTests(assets,folder);
#ifdef _WIN32
        headphoneTests(assets, folder);
#endif
        acousticSceneTests(assets,folder);
        soundBankTests(assets,folder);
        Sound audio(assets);
        audio.music("ping.wav",1,true); audio.volume(.5f);
        float data[16]{};
        audio.mix(data,8);
        check(data[0]>.2f && data[0]==data[8] && data[2]<-.2f,"PCM loop and gain");
        const float sample=data[0],fade=4.f/Sound::rate;
        audio.music("ping.wav",.5f,true,fade);
        audio.mix(data,8);
        check(data[0]==sample && data[4]==sample*.75f && data[8]==sample*.5f && data[12]==sample*.5f,
              "crossfade preserves outgoing phase and reaches new gain after four samples");
        audio.stopMusic(fade); audio.mix(data,8);
        check(data[0]==sample*.5f && data[4]==sample*.25f && data[8]==0 && data[12]==0,
              "fading stop retires the loop");
        audio.music("ping.wav",1,true,fade);
        audio.mix(data,2);
        check(data[0]==0 && data[2]==-sample*.25f,"fade-in starts at silence");
        audio.stopMusic(fade);
        audio.mix(data,8);
        check(data[0]==sample*.5f && data[4]==sample*.25f && data[8]==0,
              "interrupted fade begins at the actual gain");
        audio.music("ping.wav",1,true,fade);
        audio.mix(data,2);
        audio.music("ping.wav",1,true,fade);
        audio.mix(data,2);
        audio.music("ping.wav",1,true,fade);
        audio.stopMusic(); audio.mix(data,8);
        check(std::all_of(std::begin(data),std::end(data),[](float v){return v==0;}),
              "an immediate stop cancels earlier fades");
        rejects([&]{ audio.music("ping.wav",1,true,-.01f); },"reject negative music ramp");
        rejects([&]{ audio.stopMusic(61); },"reject excessively long music ramp");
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
        auto& camera = ctx.world.camera3d;
        for (bool ortho : {false, true}) {
            camera.ortho = ortho;
            const Vec2 sample{1091, 180};
            const auto ray = pointerRay3D(ctx, sample);
            check(ray && std::abs(camera.planeDepth(ray->origin) - camera.nearPlane) < .0001f,
                  "pointer starts at near clip plane");
            const auto far = ray->origin + ray->direction * ray->distance;
            const auto center = ray->origin + ray->direction * 5.f;
            check(std::abs(camera.planeDepth(far) - camera.farPlane) < .001f &&
                      glm::length(Vec2(ctx.project(center)) - sample) < .01f,
                  "pointer ends at far clip plane and projects back to its pixel");
            check(std::abs(ray->hitSphere(center, .5f).value_or(-1) - 4.5f) < .0001f &&
                      ray->hitSphere(ray->origin, 1.f) == 0.f && !ray->hitSphere(ray->origin - ray->direction, .5f) &&
                      !ray->hitSphere(far + ray->direction, .5f),
                  "first sphere contact on the visible segment");
            rejects([&] { ray->hitSphere(center, -1); }, "invalid pointer sphere");
        }
        check(!pointerRay3D(ctx, {-1, 99}) && !pointerRay3D(ctx, {1, 720}) && !pointerRay3D(ctx, {1280, 2}) &&
                  pointerRay3D(ctx, {0, 0}),
              "ignore pillarbox and letterbox bars");
        ctx.post("ping",5); check(ctx.events.at(0).data==5,"event payload");
        ctx.region("player",{-10,22,18,30},5);
        ctx.region("offscreen",{1500,20,5,5});
        ctx.region("tip",{1250,690,80,80},-1);
        const auto& player=ctx.regions().at("player");
        check(player.bounds.x==0 && player.bounds.w==8 && player.order==0 && player.layer==5,
              "screen region clips negative x");
        const auto& tip=ctx.regions().at("tip");
        check(ctx.regions().size()==2 && tip.bounds.h==30 && tip.bounds.w==30 && tip.order==1,
              "off-screen rectangles do not consume slots or extend past the viewport");
        rejects([&]{ctx.region("player",{1,2,3,4});},"duplicate region");
        rejects([&]{ctx.region("",{1,2,3,4});},"empty region name");
        rejects([&]{ctx.region("zero",{1,2,0,4});},"invalid region rectangle");
        ctx.world.create("path");
        rejects([&]{ctx.region("path",{1,2,3,4});},"ambiguous region name");
    }
    check(Assets::liveBytes()==before && Assets::liveFiles()==0 && Sound::liveDecodedBytes()==0,"release");
}
void presentationTests(Audio& audio) {
    Context c(audio);
    render::Presentation view;
    animation::Rig rig;
    rig.nodes.resize(2);
    rig.nodes[0].parent=1; // storage order opposite to the hierarchy
    rig.hierarchy.build(rig.nodes);
    rig.skins.push_back({{0},{Mat4(1)}});
    animation::Pose solved;
    const auto place = [&](float angle, float shape) {
        const Mat4 root=Transform{{0,0,0},{0,angle,0},{1,1,1}}.matrix();
        solved.matrices={root * Transform{{0,0,1}}.matrix(),root};
        solved.morphs={shape};
        rig.skin(solved);
    };
    place(150,0);
    view.begin(c,.5f);
    view.object(1,Mat4(1));
    check(&view.pose(1,false,rig,solved)==&solved && view.delay==0,"first draw seats solved pose");
    place(-150,1);
    ++c.frame;
    c.worldTime=1./60;
    c.world.camera3d.eye.x=c.world.camera3d.target.x=.2f;
    view.begin(c,.5f);
    const auto moved=Transform{{1,0,0}}.matrix();
    check(view.object(1,moved)[3].x==.5f && view.object(2,moved)==moved &&
          std::abs(view.time-1./120)<1e-8 && view.camera.eye.x==.1f,"view, clock and instance agree");
    const auto& shown=view.pose(1,false,rig,solved);
    check(glm::distance(Vec3(shown.palettes[0][0][3]),Vec3(0,0,-1))<1e-5f &&
          shown.morphs[0]==.5f && solved.morphs[0]==1,"short arc preserves skin, length and source weights");
    view.begin(c,.75f);
    check(view.object(1,moved)[3].x==.75f && view.pose(1,false,rig,solved).morphs[0]==.75f &&
          c.world.camera3d.eye.x==.2f && c.frame==1,"subframes keep both endpoints without simulation writes");
    c.frame+=2;
    view.begin(c,.5f);
    check(view.object(1,Mat4(1))[3].x==.25f,"a missed draw keeps one tick of lag at most");
    ++c.frame;
    view.begin(c,.3f);
    auto farAway=Transform{{4,0,0}}.matrix();
    check(view.object(1,farAway)==farAway && &view.pose(1,false,rig,solved)==&solved,"teleport drops history");
    ++c.frame;
    ++c.world.camera3d.shot;
    view.begin(c,0);
    check(view.delay==0 && view.object(1,moved)==moved,"cut has no history");
    c.frozen=true;
    view.begin(c,.5f);
    check(!view.active() && view.time==c.worldTime,"freeze shows exact tick");
    c.frozen=false;
    view.begin(c,-1);
    check(!view.active() && view.object(1,farAway)==farAway,"offline capture stays exact by default");
}
void catchupPresentationTests(Audio& audio) {
    animation::Rig rig;
    rig.nodes.resize(1);
    rig.hierarchy.build(rig.nodes);
    rig.skins.push_back({{0},{Mat4(1)}});
    rig.morphDefaults={0};
    animation::ClipLibrary::Entries clips;
    auto& clip=clips["land"];
    clip.duration=1;
    using Track=animation::Track;
    clip.tracks.push_back({Track::Translation,Track::Linear,0,{0,1},{{0,1,0,0},{0,0,0,0}}});
    clip.morphs.push_back({0,0,1,Track::Linear,{0,1},{0,1}});
    rig.library=std::make_shared<animation::ClipLibrary>(std::move(clips));
    for (int count:{1,2,3,4}) {
        Context c(audio);
        auto& shoe=c.world.create("shoe");
        auto& mesh=shoe.mesh.emplace();
        mesh.model="shoe.glb";
        mesh.animation="land";
        mesh.loop=false;
        render::Presentation view;
        view.begin(c,1);
        view.object(shoe.instance,shoe.matrix());
        view.pose(shoe.instance,false,rig,rig.evaluate(mesh));
        FixedClock clock;
        int reads=0;
        clock.advance((count+.25)*FixedClock::period,[&] {
            ++c.frame;
            c.worldTime=c.frame*FixedClock::period;
            // Contact lasts exactly one tick. Both displayed endpoints
            // would otherwise show the shoe above the ground.
            mesh.time=c.frame+1==uint64_t(count) ? 1.f : 0.f;
            shoe.position.x=c.world.camera3d.eye.x=c.world.camera3d.target.x=mesh.time;
        },[&] {
            view.retainPrevious(c,[&](const std::string& name) {
                ++reads;
                return name==mesh.model ? &rig : nullptr;
            });
        });
        const bool caught=count==2 || count==3;
        check(reads==int(caught) && c.frame==uint64_t(count) && mesh.time==0,"sample only short catch-ups");
        const auto solved=rig.evaluate(mesh);
        for (float fraction:{float(clock.fraction()),.75f}) {
            view.begin(c,fraction);
            const auto root=view.object(shoe.instance,shoe.matrix());
            const auto& shown=view.pose(shoe.instance,false,rig,solved);
            const float contact=caught ? 1-fraction : 0.f;
            check(root[3].x==contact && view.camera.eye.x==contact &&
                  shown.palettes[0][0][3].y==1-contact && shown.morphs[0]==contact &&
                  view.delay==(count>3 ? 0.f : 1-fraction),"camera, root and skin share the last two fixed ticks");
        }
    }
    FixedClock clock;
    int ticks=0,saved=0;
    clock.advance(5*FixedClock::period,[&]{ ++ticks; },[&]{ saved=ticks; },2);
    check(ticks==2 && saved==1 && !clock.dropped(),"paced replay samples before its actual final tick");
}
void pointerViewTests() {
    const auto root = pathFromUtf8(TEST_OUTPUT) / "pointer";
    writeJsonFile(root/"game.json",Json::parse(R"({"id":"pointer","width":640,"height":360,
        "scene":"scenes/look.json","script":"assets/scripts/main.lua"})"));
    writeJsonFile(root/"scenes/look.json",Json::parse(R"({"name":"look","entities":[
        {"id":"column","position":[2.5,1,-0.4],"body3d":{"size":[0.3,4,0.4]}}]})"));
    const std::string code=R"lua(
local yaw=0
return {update=function(c)
    if c.held("POINTER_LOCK") and not c.pressed("POINTER_LOCK") then
        yaw=yaw+math.rad(c.mouseDelta()[1]*.2)
    end
    local x,z=math.sin(yaw),math.cos(yaw)
    local p={eye={.4*z+4*x,1,4*z-.4*x},target={.4*z,1,-.4*x}}
    if c.held("Z") then c.camera3D(p) return end
    c.camera3D(p,{pivot={0,1,0},sensitivity={.2,.1},pitch={-30,35},radius=.16},
               {center={x,1,0},height=1.2,radius=.42,feather=.31})
    assert(math.abs(c.camera3D().eye[1]-p.eye[1])<.0001)
end}
)lua";
    writeBytes(root/"assets/scripts/main.lua",Bytes(code.begin(),code.end()));
    Runtime app({root},{},true);
    app.start();
    auto& c=app.context();
    render::Presentation view;
    c.input.key("POINTER_LOCK",true);
    c.input.move({100,0});
    app.tick();
    view.begin(c,.3f);
    const Vec3 rest(.4f,1,4);
    check(view.camera.eye==rest,"ignore initial pointer warp");
    const auto window=render::sightline(c.world.camera3d);
    check(window.axis==Vec4(-.4f,0,-4,.42f) && window.size.y==.31f && window.size.x==.6f,
          "cutaway tracks a world point independently of the viewing axis");
    auto ortho=c.world.camera3d;
    ortho.ortho=true;
    check(render::sightline(ortho).axis==Vec4(0),"no perspective cutaway in orthographic mode");
    c.input.move({200,0});
    view.begin(c,.7f);
    const auto goal=Vec3(Transform{{0,0,0},{0,20,0}}.matrix()*Vec4(rest,1));
    check(glm::distance(view.camera.eye,goal)<1.e-5f && c.world.camera3d.eye==rest &&
          c.input.delta==Vec2(100,0),"an event between ticks orbits a shoulder without consuming input");
    view.begin(c,.9f);
    check(glm::distance(view.camera.eye,goal)<1.e-5f,"preview is absolute, never accumulated twice");
    app.tick();
    view.begin(c,.04f);
    check(view.camera.cutaway && std::abs(view.camera.cutaway->center.x-.04f*std::sin(glm::radians(20.f)))<1.e-5f,
          "the cutaway follows the interpolated actor, independent of the pointer's presentation angle");
    check(glm::distance(view.camera.eye,goal)<1.e-5f && c.input.delta==Vec2(0) &&
          glm::distance(c.world.camera3d.eye,goal)<1.e-5f,"a consumed turn does not rewind at tick rollover");
    c.input.move({550,0});
    view.begin(c,1);
    check(glm::distance(view.camera.eye,goal)<1.e-5f,"block a preview through a pillar");
    c.input.move({200,500});
    view.begin(c,1);
    check(std::abs(view.camera.eye.y-1.f-4*std::sin(glm::radians(35.f)))<1.e-5f,"limit pointer elevation");
    c.input.key("POINTER_LOCK",false);
    view.begin(c,1);
    check(glm::distance(view.camera.eye,goal)<1.e-5f,"release suppresses pending pointer motion");
    c.input.key("Z",true);
    app.tick();
    check(!c.world.camera3d.pointer,"ordinary camera write ends tracking");
    check(!c.world.camera3d.cutaway && render::sightline(c.world.camera3d).axis==Vec4(0),
          "ordinary camera write ends cutaway");
}
void runtimeTests() {
    pointerViewTests();
    auto base=pathFromUtf8(TEST_OUTPUT)/"game";
    const auto file=base/"scenes/demo.json";
    writeJsonFile(base/"game.json",Json::parse(R"({"id":"demo","width":320,"height":180,"scene":"scenes/demo.json","config":{"step":3}})"));
    Json scene=Json::parse(R"({"name":"demo","entities":[{"id":"player","sprite":{"columns":4,"frames":4,"fps":12}}]})");
    writeJsonFile(file,scene);
    scene["name"]="other";
    writeJsonFile(base/"second.json",scene);
    Runtime app({base},GraphicsFactory{},true);
    app.start("scenes/demo.json",91);
    presentationTests(app.context().audio);
    catchupPresentationTests(app.context().audio);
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
    const auto paired = app.control(Json::parse(R"({"steps":[
      {"op":"set","path":"/state/a~1b","value":[null,{"score":3}]},
      {"op":"set","path":"/state/goal~0","value":[null,{"score":3}]},
      {"op":"assert","path":"/state/a~1b","eqPath":"/state/goal~0"},
      {"op":"assert","path":"/state/a~1b/0","eqPath":"/state/goal~0/0"},
      {"op":"set","path":"/state/goal~0/1/score","value":4},
      {"op":"assert","path":"/state/a~1b/1/score","eqPath":"/state/goal~0/1/score"},
      {"op":"assert","path":"/state/a~1b/0","eqPath":"/state/absent"},
      {"op":"assert","path":"/state/absent","eqPath":"/state/goal~0/0"},
      {"op":"assert","path":"/state/absent","eqPath":"/state/missing"}
    ]})"),
                                    base);
    const auto& values = paired.at("assertions");
    check(!paired.at("ok") && values.size() == 6 && values[0]["ok"] && values[1]["ok"],
          "eqPath compares nested values and present nulls on one snapshot");
    check(!values[2]["ok"] && values[2]["actual"] == 3 && values[2]["expectedValue"] == 4 &&
              values[2]["expectedFound"] &&
              paired["errors"][0].get<std::string>().find("/state/goal~0/1/score") != std::string::npos,
          "eqPath reports both sides of a mismatch and reads each new step");
    check(!values[3]["ok"] && !values[3]["expectedFound"] && !values[4]["ok"] && !values[4]["found"] &&
              !values[5]["ok"] && !values[5]["found"] && !values[5]["expectedFound"],
          "a missing path is not a null value, even when both paths are missing");
    auto watched=Json::parse(R"({"trace":{"paths":["/state/maybe","/input/keys","/config/step"]},
      "steps":[{"op":"pause","value":true},{"op":"advance","frames":9},
      {"op":"step","frames":2},{"op":"set","path":"/state/maybe","value":null},
      {"op":"step","frames":1},{"op":"tap","key":"L"},{"op":"reset"},{"op":"step","frames":2}]})");
    auto summary=app.replay(watched,base);
    const auto& changes=summary.at("trace");
    const auto& rows=changes.at("rows");
    check(summary["ok"] && changes.at("ticks")==7 && changes.at("sampled")==7 && rows.size()==5,
          "sample only simulated ticks, compact identical values");
    check(rows[0]["tick"]==1 && !rows[0]["values"].contains("/state/maybe") &&
          rows[1]["tick"]==3 && rows[1]["values"].at("/state/maybe").is_null() &&
          rows[2]["tick"]==4 && rows[2]["values"].at("/input/keys")==Json::array({"L"}) &&
          rows[3]["tick"]==5 && rows[4]["tick"]==6 && rows[4]["frame"]==1 &&
          rows[4]["generation"]!=rows[3]["generation"],"distinguish missing, null, tap edges and resets");
    watched["trace"]=Json::parse(R"({"paths":["/entities/player/position/0","/state/phase"],
                                    "start":2,"end":6,"every":2,"changes":false,"limit":2})");
    auto limited=app.control(watched);
    check(limited["ok"] && limited["trace"]["truncated"] && limited["trace"]["firstOmitted"]==6 &&
          limited["trace"]["rows"].size()==2 && limited["trace"]["rows"][1]["tick"]==4 &&
          limited["trace"]["rows"][0]["values"].contains("/entities/player/position/0") &&
          limited["final"]["frame"]==2,"trace limit never shortens gameplay or returns partial rows");
    for (const auto* invalid:{R"({"paths":["/state","/state"]})",R"({"paths":[]})",
                              R"({"paths":["/bad~pointer"]})",R"({"paths":["/state"],"every":0})",
                              R"({"paths":["/state"],"start":4,"end":3})"}) {
        watched["trace"]=Json::parse(invalid);
        const auto invalidTrace=app.control(watched);
        check(!invalidTrace["ok"].get<bool>() && app.context().frame==2,"reject invalid trace before commands");
    }
    auto conflict=script;
    conflict["trace"]={{"paths",Json::array({"/state"})}};
    check(!app.control(conflict).at("ok").get<bool>() && app.context().frame==2,
          "benchmark cannot be instrumented");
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
void dataReloadTests() {
    const auto root=pathFromUtf8(TEST_OUTPUT)/"data-reload";
    const auto manifest=root/"game.json", level=root/"scenes/main.json", tuning=root/"assets/tuning.JSON";
    const auto image=root/"assets/blob.bin", extra=root/"assets/extra.json";
    Json cfg=Json::parse(R"({"id":"demo","width":320,"height":180,"scene":"scenes/main.json",
        "config":{"step":1,"tuning":"assets/tuning.JSON"},"preload":["assets/tuning.JSON","assets/blob.bin"]})");
    Json scene=Json::parse(R"({"name":"old","entities":[{"id":"player"}]})");
    writeJsonFile(manifest,cfg); writeJsonFile(level,scene);
    writeJsonFile(tuning,1); writeJsonFile(extra,2); writeBytes(image,Bytes{1,2,3});
    Runtime app({root},{},true);
    app.start({},53);
    check(app.inspect()["resources"]["count"]==4 && app.context().state["tuning"]==1,
          "JSON preloads and readJson share one document");
    check(app.context().readJson("assets/extra.json")==2,"cache optional JSON");
    app.context().save("slot",7);
    app.beginRecording();
    app.control({{"op","pause"},{"value",true}});
    const auto reload=[&]{return app.control({{"op","reloadData"}});};
    const auto before=app.inspect();
    writeBytes(tuning,Bytes{'{'});
    auto bad=reload();
    check(!bad["ok"].get<bool>() && bad["final"]["generation"]==before["generation"] &&
          bad["final"]["resources"]==before["resources"] && app.context().readJson("assets/tuning.JSON")==1,
          "invalid preloaded JSON keeps old data intact");
    writeJsonFile(tuning,3); writeJsonFile(extra,4);
    cfg["config"]["sound"]="assets/bad.wav"; cfg["config"]["diagnostic"]="failure";
    writeBytes(root/"assets/bad.wav",Bytes{0}); writeJsonFile(manifest,cfg);
    const auto prior=app.inspect()["resources"], counts=app.released();
    bad=reload();
    check(bad["ok"]==false && bad["reload"]["mode"]=="data" &&
          bad["final"]["resources"]==prior && app.released()==counts,"discard media added by failed candidate");
    check(bad["final"]["warnings"].empty() && bad["final"]["logs"].empty() &&
          bad["reload"]["diagnostics"]["logs"]==Json::array({"failure"}) &&
          bad["reload"]["diagnostics"]["warnings"].size()==2,"isolate failed start diagnostics");
    cfg["config"].erase("sound"); cfg["config"]["step"]=7; writeJsonFile(manifest,cfg);
    scene["name"]="invalidAfterStart"; writeJsonFile(level,scene);
    bad=reload();
    check(bad["ok"]==false && app.context().load("slot")==7 && app.released()==counts &&
          app.recording()["steps"].empty(),"rejected data session discards saves, caches and reload event");
    check(bad["final"]["warnings"].empty() && bad["reload"]["diagnostics"]["warnings"].back()=="discarded stop",
          "candidate stop warnings are isolated");
    cfg["config"]["diagnostic"]="success"; writeJsonFile(manifest,cfg);
    scene["name"]="fixed"; writeJsonFile(level,scene);
    const auto good=reload();
    check(good["ok"]==true && good["reload"]["mode"]=="data" && good["reload"]["checkedFiles"]==1 &&
          good["reload"]["checkedBytes"]==3 && good["final"]["generation"]==2 &&
          good["final"]["paused"]==true && good["final"]["seed"]==53 && good["final"]["frame"]==0,
          "reload retains pause and seed, replaces one generation without simulation");
    check(app.context().world.name=="fixed" && app.context().state["tuning"]==3 &&
          app.context().readJson("assets/extra.json")==4,"refresh scene, preloaded and later referenced JSON");
    check(good["final"]["logs"]==Json::array({"success"}) && good["final"]["warnings"].size()==2,
          "commit diagnostics once on successful replacement");
    app.context().input.key("A",true); app.tick();
    const auto trace=app.recording();
    check(trace["steps"].at(0)["op"]=="reloadData" && trace["recordedTicks"]==1 &&
          app.context().world.get("player").position.x==7,"new config effective on first tick");
    const auto replay=app.replay(trace,root);
    check(replay["ok"]==true && app.context().world.get("player").position.x==7,"replay data reload");
    writeJsonFile(tuning,5); app.reset();
    check(app.context().state["tuning"]==3,"reset uses approved data snapshot");
    const auto time=fs::last_write_time(image);
    writeBytes(image,Bytes{1,3,2}); fs::last_write_time(image,time);
    const auto fresh=reload();
    check(fresh["ok"]==true && fresh["reload"]["mode"]=="full" &&
          fresh["reload"]["changedFile"]=="assets/blob.bin" && app.context().state["tuning"]==5,
          "equal-size, equal-mtime media change forces full reload");
    cfg["preload"]=Json::array(); writeJsonFile(manifest,cfg);
    const auto removed=reload();
    check(removed["ok"]==true && removed["reload"]["preloadChanged"]==true &&
          !removed["final"]["resources"]["files"].contains("assets/blob.bin"),"removed preload evicts raw bytes");
    app.stop();
    check(Assets::liveBytes()==0 && Assets::liveFiles()==0 && Sound::liveDecodedBytes()==0,
          "release all reload caches");
}
void mediaReloadTests() {
    // No GL context is required to check how Runtime selects a renderer and
    // tracks its raw dependencies. data_reload.py also uses both real GPUs.
    struct Probe final : Graphics {
        Assets& assets;
        std::set<std::string> textures;
        explicit Probe(Assets& source) : assets(source) {}
        void prepare(const Context& c,const Json&) override {
            for (const auto& p:c.particles)
                if (textures.insert(p.texture).second) assets.bytes(p.texture);
        }
        void draw(const Context&, int, int, bool, FrameSample*, bool, float) override {}
        Bytes capture() const override { return {}; }
        Json stats() const override { return {{"textures",textures.size()}}; }
        int drawCalls() const override { return 0; }
    };
    const auto root=pathFromUtf8(TEST_OUTPUT)/"media-reload", manifest=root/"game.json";
    auto cfg=Json::parse(R"({"id":"demo","width":320,"height":180,"scene":"scenes/main.json",
        "config":{"particle":"assets/a.png"},"preload":["assets/song.wav"]})");
    writeJsonFile(manifest,cfg);
    writeJsonFile(root/"scenes/main.json",Json::parse(R"({"name":"test","entities":[{"id":"player"}]})"));
    for (const auto* name:{"a.png","b.png","c.png"}) writeBytes(root/"assets"/name,Bytes{1,2,3});
    for (const auto* name:{"song.wav","start.wav","later.wav"}) writeBytes(root/"assets"/name,sound);
    Runtime app({root},[](Assets& assets){ return std::make_unique<Probe>(assets); },true);
    app.start();
    const auto reload=[&]{writeJsonFile(manifest,cfg); return app.control({{"op","reloadData"}});};
    const auto initial=app.inspect()["resources"];
    cfg["config"]["particle"]="assets/absent.png";
    const auto failed=reload();
    check(failed["ok"]==false && failed["final"]["resources"]==initial,
          "failed startup particle cannot mutate old renderer");
    for (const auto* name:{"assets/b.png","assets/c.png","assets/a.png"}) {
        cfg["config"]["particle"]=name;
        const auto next=reload();
        const auto& resources=next["final"]["resources"];
        check(next["ok"]==true && next["reload"]["mode"]=="data" && next["reload"]["reusedGraphics"]==false &&
              resources["count"]==4 && resources["files"].contains(name) && resources["files"].contains("assets/song.wav") &&
              resources["gpu"]["textures"]==1,"replace startup texture without accumulating raw data or losing PCM input");
    }
    check(reload()["reload"]["reusedGraphics"]==true,"unchanged particle can reuse prepared renderer");
    cfg["config"]["sound"]="assets/start.wav";
    check(reload()["final"]["audio"]["clips"]==2,"play outside preload during startup");
    auto cues=app.replay(Json::parse(R"({"trackAudio":true,"steps":[{"op":"advance","frames":3},{"op":"reset"}]})"),root);
    check(cues["ok"]==true && cues["audioOverflow"]==false && cues["audioEvents"].size()==4 &&
          cues["audioEvents"][0]["kind"]=="reset" && cues["audioEvents"][1]["file"]=="assets/start.wav" &&
          cues["audioEvents"][2]["tick"]==3 && cues["audioEvents"][3]["tick"]==3,
          "startup and repeat cues use cumulative simulation ticks");
    auto batch=app.control(Json::parse(R"({"trackAudio":true,"steps":[{"op":"advance","frames":8},{"op":"reset"}]})"));
    check(batch["audioEvents"][1]["tick"]==8 && !app.control({{"op","inspect"}}).contains("audioEvents"),
          "audio trace is local to one control request");
    cfg["config"]["sound"]="assets/later.wav";
    const auto other=reload();
    check(other["reload"]["dynamicMedia"]==true && other["reload"]["mode"]=="full" &&
          other["final"]["audio"]["clips"]==2 && !other["final"]["resources"]["files"].contains("assets/start.wav"),
          "discard no longer referenced startup audio");
    cfg["config"].erase("sound");
    check(reload()["final"]["audio"]["clips"]==1,"release non-preloaded audio on reload");
    const Json seek={{"scene","scenes/main.json"},{"seed",app.context().seed},{"trackAudio",true},
        {"trackSessions",true},{"steps",Json::array({{{"op","key"},{"key","W"},{"down",true}},
                                                    {{"op","advance"},{"frames",3}}})}};
    const auto cold=app.replay(seek,root);
    const auto warm=app.replay(seek,root,Runtime::ReplayMedia::mounted);
    check(cold["ok"]==true && warm["ok"]==true && warm["reusedMedia"]==true &&
          warm["sessionTicks"]==cold["sessionTicks"] && warm["audioEvents"]==cold["audioEvents"] &&
          warm["final"]["state"]==cold["final"]["state"] && warm["final"]["input"]==cold["final"]["input"] &&
          warm["final"]["entities"]==cold["final"]["entities"],"mounted seek rebuilds the simulation");
    app.context().audio.play("assets/later.wav");
    check(app.replay(seek,root,Runtime::ReplayMedia::mounted)["reusedMedia"]==false,
          "seek discards dynamically added media");
    auto different=seek;
    different["seed"]=app.context().seed+1;
    check(app.replay(different,root,Runtime::ReplayMedia::mounted)["reusedMedia"]==false,
          "new seed never uses the old renderer");
    app.context().audio.play("assets/later.wav");
    app.reset();
    const auto clean=reload();
    check(clean["reload"]["dynamicMedia"]==true && clean["final"]["audio"]["clips"]==1,
          "reset cannot make lazily loaded audio permanent");
    app.stop();
    check(Assets::liveBytes()==0 && Sound::liveDecodedBytes()==0,"release media after switching dependencies");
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
void platformTests() {
    Input keys;
    const std::vector<std::string> aliases{"SPACE","Z","MOUSE:LEFT","SPACE"};
    keys.key("Z",true);
    keys.button("LEFT",true);
    keys.key("Z",false);
    auto action=keys.action(aliases);
    check(action.held && action.pressed && !action.released,"logical OR: hand-off within tick");
    keys.endFrame();
    keys.key("SPACE",true);
    keys.button("LEFT",false);
    check(!keys.action(aliases).pressed && !keys.action(aliases).released,"second binding does not retrigger");
    keys.key("SPACE",false);
    check(keys.action(aliases).released && !keys.action(aliases).held,"last binding releases");
    keys.endFrame();
    keys.key("Z",true);
    keys.key("Z",false);
    check(keys.action(aliases).pressed && keys.action(aliases).released,"logical tap between ticks");
    keys.clear();
    check(keys.action(aliases).cancelled && !keys.action(aliases).pressed,"clear cancels edges");
    keys.endFrame();
    check(!keys.cancelled() && keys.action(aliases,true).cancelled,"explicit one-tick cancellation");

    const Bounds2D box{0,0,8,8};
    const std::vector<Platform2D> wall{{"thin",{50,-50,.25,200}}};
    auto m=move2D(box,150,31,wall);
    check(m.box.x==42 && m.box.y==31 && m.blockedX && !m.blockedY && !m.stuck,"sweep and slide");
    check(m.hits.rightId=="thin" && m.hits.leftId.empty(),"rightward sweep hit");
    check(m.contacts.rightId=="thin" && !m.contacts.grounded(),"side contact is not support");
    m=move2D({80,0,8,8},-100,0,wall);
    check(m.box.x==50.25 && m.contacts.leftId=="thin","sweep left");
    check(m.hits.leftId=="thin","leftward sweep hit");
    m=move2D({42,150,8,8},0,0,wall);
    check(!m.contacts.grounded() && m.contacts.rightId.empty(),"point contact is not a surface");
    // An axis-at-a-time teleport would pass straight through this obstacle.
    const std::vector<Platform2D> post{{"post",{30,25,1,12}}};
    m=move2D(box,100,100,post);
    check(m.blockedX && m.box.x==22 && m.box.y==100 && m.contacts.rightId.empty(),"diagonal crossing");
    check(m.hits.rightId==post[0].id,"impact survives sliding beyond the obstacle");
    const std::vector<Platform2D> gap{{"right",{20,16,40,5}},{"left",{-20,16,40,5}}};
    m=move2D({12,8,8,8},15,2,gap);
    check(m.box.x==27 && m.box.y==8 && m.contacts.floorId=="right" && !m.blockedX,"tile seam");
    const std::vector<Platform2D> bridge{{"bridge",{-15,12,60,1},0,0,true}};
    check(move2D({0,20,8,8},0,-30,bridge).box.y==-10,"one-way from below");
    m=move2D({0,10,8,8},0,-6,bridge);
    check(m.box.y==4 && !m.blockedY && !m.contacts.grounded(),"upward flush is not a landing");
    const std::vector<Platform2D> sinking{{"lift",{-15,12,60,1},0,5,true}};
    check(!move2D(box,0,4,sinking).contacts.grounded(),"descending through a faster descending top");
    const std::vector<Platform2D> crossing{
        {"a",{-15,12,60,1},8,5,true},{"b",{-15,12,60,1},2,0,true}};
    m=move2D(box,0,4,crossing);
    check(m.blockedY && m.contacts.floorId=="b","only the blocking top participates at a crossing");
    check(m.hits.floorId=="b" && m.contacts.passing==std::vector<std::string>{"a"},"distinguish crossed lift");
    {
        Platformer p{box};
        p.vy=240;
        p.dashReady=false;
        p.step({},sinking,{.gravity=0});
        auto jump=p;
        const std::vector<Platform2D> lower{{"lift",{-15,17,60,1},0,5,true}};
        p.step({},lower,{.gravity=0});
        check(!p.contacts.grounded() && p.box.y==8 && !p.dashReady && !p.grace,"no recapture while passing");
        jump.step({.jump=true,.jumpHeld=true},lower,{.gravity=0});
        check(!jump.jumped && !jump.dashReady && jump.reason=="queued","no jump from a receding top");
        auto reverse=Platformer{box};
        reverse.vy=240;
        reverse.step({},sinking,{.gravity=0});
        reverse.step({},std::vector<Platform2D>{{"lift",{-15,10,60,1},0,-2,true}},{.gravity=0});
        check(reverse.landed && reverse.box.y==2 && reverse.hits.floorId=="lift","reversing lift can catch immediately");
        auto rider=Platformer{box};
        rider.vy=240;
        rider.step({},crossing,{.gravity=0});
        const std::vector<Platform2D> separate{
            {"a",{-7,17,60,1},8,5,true},{"b",{-13,12,60,1},2,0,true}};
        rider.step({.jump=true,.jumpHeld=true},separate,{.gravity=0,.inherit=.5});
        check(rider.jumped && rider.vx==60,"inherit the actual support after overlapping a receding top");
    }
    {
        Platformer p{box};
        p.vy=240;
        p.step({.jump=true,.jumpHeld=true},crossing,{.gravity=0,.inherit=.5});
        check(p.jumped && p.reason=="buffer" && p.vx==60,"buffer takes momentum from the actual support");
    }
    m=move2D(box,0,500,bridge);
    check(m.box.y==4 && m.contacts.floorId=="bridge","one-way high speed landing");
    check(move2D({-30,11,8,8},50,0,bridge).box.x==20,"one-way from the side");
    const std::vector<Platform2D> rising{{"lift",{0,-10,30,1},0,-50,true}};
    m=move2D(box,0,0,rising);
    check(m.box.y==-18 && m.contacts.floorId=="lift","relative sweep from a moving platform");
    const std::vector<Platform2D> moving{{"lift",{4,6,30,2},4,-2}};
    {
        Platformer rider{{0,0,30,36}};
        const std::vector<Platform2D> raft{{"raft",{29,34,120,6},0,-2,true}};
        rider.step({},raft,{.gravity=1920,.corner=5});
        check(rider.box.x==0 && rider.box.y==-2 && rider.contacts.grounded() && rider.correction==0 &&
              rider.hits.floorId=="raft" && rider.hits.ceilingId.empty(),"rising support is not a ceiling");
        auto ceiling=move2D(box,0,-8,std::vector<Platform2D>{{"roof",{0,-7,20,4}}});
        check(ceiling.hits.ceilingId=="roof" && ceiling.hits.floorId.empty(),"hit roof from below");
    }
    {
        PlatformTuning options;
        const Controls2D press{.jump=true,.jumpHeld=true,.drop=true};
        const std::vector<Platform2D> seam{
            {"a",{0,8,5,2},0,0,true},{"b",{5,8,5,2},0,0,true},{"c",{0,9,12,.2},0,0,true}};
        Platformer p{box};
        p.step(press,seam,options);
        check(p.jumped && !p.dropped,"drop requires explicit tuning");
        options.dropSpeed=130;
        p=Platformer{box};
        p.grace=p.queued=6;
        p.step(press,seam,options);
        check(p.dropped && p.reason=="drop" && p.dropId=="a" && !p.jumped && p.queued==0,
              "consume both the drop and the jump at a platform seam");
        check(p.landed && p.box.y==1 && p.contacts.floorId=="c" && p.contacts.oneWayFloor,
              "sweep still hits a one-way surface one pixel below");
        p.step({},seam,options);
        check(!p.dropped && p.dropId.empty() && !p.jumped && p.contacts.floorId=="c","drop consumed once");
        auto mixed=seam;
        mixed[1].oneWay=false;
        p=Platformer{box};
        p.step({},mixed,options);
        check(!p.contacts.oneWayFloor && p.contacts.floorId=="a","a solid under either foot prevents a drop");
        p.step(press,mixed,options);
        check(!p.dropped && p.jumped,"ordinary jump on a mixed seam");
        p=Platformer{box};
        p.step({.cancelled=true,.drop=true},seam,options);
        check(!p.dropped && p.contacts.oneWayFloor && p.box.y==0,"cancel drop");
        const std::vector<Platform2D> down{{"raft",{0,18,30,1},0,10,true}};
        p=Platformer{box};
        p.step(press,down,options);
        check(p.box.y>10 && p.grace==0 && p.dropped && !p.contacts.grounded(),
              "drop past the descending raft without inheriting jump grace");
        p.step({},std::vector<Platform2D>{{"raft",{0,18,30,1},0,0,true}},options);
        check(!p.contacts.grounded() && p.box.y>12,"no recapture on next step");
        options.dashSpeed=240;
        p=Platformer{box};
        p.step({.dash=true,.drop=true},seam,options);
        check(p.dashed && !p.dropped,"a legal dash takes priority over a drop");
        options.dropSpeed=-1;
        rejects([&] {p.step({},seam,options);},"invalid downward speed");
    }
    Platformer player{box};
    player.step({},moving);
    check(player.box.x==4 && player.box.y==-2 && player.vy==0 && player.contacts.grounded(),"rider carry");
    PlatformTuning t;
    t.inherit=.5;
    Controls2D press;
    press.jump=press.jumpHeld=true;
    player=Platformer{box};
    player.step(press,moving,t);
    check(player.vx==120 && player.vy==-560 && player.jumped,"inherit horizontal and upward lift only");
    const std::vector<Platform2D> wedge{{"wall",{12,0,4,80}},{"push",{8,0,4,80},12,0}};
    check(move2D(box,0,0,wedge).stuck,"opposing constraints report crush");
    const std::vector<Platform2D> lip{{"lip",{0,8,8,4}}};
    t={};
    t.coyote=3; t.speed=480; t.accel=28800;
    for (int tick=1; tick<=4; ++tick) {
        player=Platformer{box};
        player.step({.right=true},lip,t);
        check(!player.contacts.grounded() && player.grace==3,"leave ledge on tick zero");
        for (int i=1;i<tick;++i) player.step({},lip,t);
        player.step(press,lip,t);
        check(player.jumped==(tick<=3),"inclusive coyote boundary");
    }
    const std::vector<Platform2D> floor{{"deck",{-50,12,100,4}}};
    t={};
    t.gravity=0; t.buffer=3;
    player=Platformer{box};
    player.vy=60;
    player.step(press,floor,t);
    check(player.queued==3 && !player.jumped,"jump buffered before landing");
    auto canceled=player;
    canceled.step({.cancelled=true},floor,t);
    check(canceled.queued==0 && canceled.canceled,"focus loss discards queue");
    for (int i=0;i<3;++i) player.step({.jumpHeld=true},floor,t);
    check(player.landed && player.jumped && !player.contacts.grounded() && player.queued==0 &&
          player.reason=="buffer" && player.vy==-500,"buffer fired on last eligible landing");
    player.step({.jumpHeld=true},floor,t);
    check(!player.jumped && player.vy==-500 && player.box.y<4,"queued press consumed once");
    player.step({},floor,t);
    check(player.vy==-225,"release cuts ascent once");
    player.step({},floor,t);
    check(player.vy==-225,"cut does not accumulate");
    player=Platformer{{42,0,8,8}};
    t.wallJump=280; t.wallSlide=40;
    player.vy=200;
    player.step({.right=true},wall,t);
    check(player.vy==40 && player.contacts.rightId=="thin","controlled wall slide");
    player.step(press,wall,t);
    check(player.vx==-280 && player.vy==-500 && player.lockLeft==6 && player.face==-1,"wall rebound");
    t.speed=60; t.airAccel=t.airBrake=3600;
    player=Platformer{{42,0,8,8}};
    player.step({.left=true},wall,t);
    player.step(press,wall,t);
    check(!player.jumped && !player.wallAssisted,"strict side contact by default");
    t.wallReach=3; t.wallGrace=3;
    player=Platformer{{42,0,8,8}};
    player.step({.left=true},wall,t);
    check(player.wallLeft==3 && player.wallId=="thin" && player.wallSide==1 && player.contacts.rightId.empty(),
          "leaving a real wall arms grace without extending physical contacts");
    auto detached=player;
    for (int tick=1; tick<=4; ++tick) {
        auto late=detached;
        for (int n=1;n<tick;++n) late.step({},wall,t);
        late.step(press,wall,t);
        check(late.wallAssisted==(tick<=3) && late.jumped==(tick<=3),"inclusive wall grace boundary");
        if (late.jumped) {
            check(late.reason=="wall" && late.vx==-280 && late.wallLeft==0 && late.wallId.empty(),
                  "assist launches from recorded side, consumed exactly once");
            late.step(press,wall,t);
            check(!late.jumped && !late.wallAssisted,"no repeated kick");
        }
    }
    player=Platformer{{50.25,0,8,8}};
    for (int i=0;i<3;++i) player.step({.right=true},wall,t);
    auto beyond=player;
    player.step(press,wall,t);
    check(player.wallAssisted && player.vx==280,"left wall at reach limit");
    beyond.box.x+=.01;
    beyond.step(press,wall,t);
    check(!beyond.jumped,"wall beyond reach");
    player=Platformer{{41,0,8,8}};
    player.step(press,wall,t);
    check(!player.jumped,"proximity without prior contact is insufficient");
    for (const auto& changed:std::vector<std::vector<Platform2D>>{
         {{"other",{50,-50,.25,200}}}, {{"thin",{50,8,.25,200}}}, {{"thin",{50,-50,.25,200},0,0,true}},
         {{"thin",{50,-50,.25,200}},{"intervening",{49.5,0,.25,200}}}}) {
        auto invalid=detached;
        invalid.step(press,changed,t);
        check(!invalid.wallAssisted && !invalid.jumped,"no wall jump after lost or occluded support");
    }
    auto cleared=detached;
    cleared.step({.cancelled=true},wall,t);
    cleared.step(press,wall,t);
    check(!cleared.jumped && cleared.wallLeft==0,"cancel clears wall history");
    t.wallReach=16.1;
    rejects([&] { detached.step(press,wall,t); },"bounded wall assist");
    t={}; t.dashSpeed=6000; t.dashSteps=2;
    player=Platformer{box};
    player.step({.right=true,.up=true,.dash=true},wall,t);
    check(player.dashed && player.box.x==42 && player.box.y<-70 && player.dashLeft==1,"diagonal dash");
    player.step({},wall,t);
    check(!player.dashReady && !player.dashLeft && !player.dashed,"dash end and recovery");
    player.step({.dash=true},wall,t);
    check(!player.dashed && player.reason=="dash_locked","no repeated midair dash");
    t={}; t.dashSpeed=300; t.dashSteps=5;
    player=Platformer{box};
    player.step({.right=true,.dash=true},{},t);
    const auto ongoing=player;
    player.dashReady=true;
    player.step({.dash=true},{},t);
    check(player.reason=="dash_locked" && !player.dashQueued,"strict dash lock by default");
    t.dashBuffer=4;
    player=ongoing;
    player.step({.dash=true},{},t);
    check(player.reason=="dash_locked" && !player.dashQueued,"a future recharge cannot be borrowed");
    player=ongoing;
    player.dashReady=true;
    player.step({.left=true,.up=true,.dash=true},{},t);
    check(player.reason=="dash_queued" && player.dashQueued==4 && player.queuedDashX==-1 &&
          player.queuedDashY==-1 && !player.dashed,"charged dash remembers early diagonal");
    auto lost=player;
    lost.step({.cancelled=true},{},t);
    check(!lost.dashQueued && !lost.dashLeft && !lost.queuedDashX && !lost.dashed,"clear discards dash press");
    lost=player; lost.dashReady=false;
    lost.step({},{},t);
    check(!lost.dashQueued && !lost.dashed,"lost charge cancels buffer");
    for (int i=0;i<3;++i) player.step({},{},t);
    check(!player.dashLeft && player.dashQueued==1 && !player.dashed,"exactly one eligible step left");
    auto direct=player;
    direct.step({.down=true,.dash=true},{},t);
    check(direct.dashed && !direct.dashBuffered && direct.vy==300 && direct.vx==0,"new direction wins");
    player.step({.right=true},{},t);
    check(player.dashed && player.dashBuffered && player.face==-1 && player.vx<0 && player.vx==player.vy &&
          !player.dashReady && !player.dashQueued && !player.queuedDashY,"release keeps buffered direction");
    player.step({},{},t);
    check(!player.dashed && !player.dashBuffered,"buffer consumed exactly once");
    t.dashBuffer=3;
    player=ongoing; player.dashReady=true;
    player.step({.dash=true},{},t);
    for (int i=0;i<3;++i) player.step({},{},t);
    check(!player.dashLeft && !player.dashQueued && player.reason=="dash_expired","one step too early");
    player.step({},{},t);
    check(!player.dashed && player.dashReady,"expiration preserves charge");
    const std::vector<Platform2D> edge{{"ceiling",{6,-8,20,4}}};
    player=Platformer{box}; player.vy=-420;
    t={}; t.gravity=0; t.corner=1;
    player.step({},edge,t);
    check(player.contacts.ceilingId=="ceiling" && player.box.y==-4 && player.vy==0,"corner too wide");
    player=Platformer{box}; player.vy=-420; t.corner=2;
    player.step({},edge,t);
    check(player.correction==-2 && player.box.y==-7 && player.vy==-420,"bounded upward correction");
    auto narrow=edge;
    narrow.push_back({"no-skip",{-1,0,.1,10}});
    player=Platformer{box}; player.vy=-420;
    player.step({},narrow,t);
    check(player.correction==0 && player.box.y==-4,"correction cannot cross a wall");
    rejects([&]{ move2D({0,0,-1,4},0,0,wall); },"negative bounds");
    rejects([&]{ move2D(box,std::numeric_limits<double>::infinity(),0,wall); },"nonfinite sweep");
    auto duplicate=gap; duplicate[1].id=duplicate[0].id;
    rejects([&]{ move2D(box,0,0,duplicate); },"duplicate platform identity");
}

void sequenceTests() {
    ClipPlayer p;
    Clip2D clip{12,3,2,false,{{3,"hit"},{0,"ready"},{3,"sound"},{5,"recover"}}};
    p.advance("act",clip,0);
    check(p.frame==12 && p.events.empty() && p.pending,"paused on first frame");
    p.advance("act",clip);
    check(p.step==0 && p.events==std::vector<std::string>{"ready"},"first entry");
    p.advance("act",clip,3);
    check(p.frame==13 && p.events==std::vector<std::string>{"hit","sound"},"markers in stable order");
    p.advance("act",clip,0);
    check(p.events.empty() && p.step==3,"paused marker cannot repeat");
    p.advance("act",clip,8);
    check(p.frame==14 && p.done && p.events==std::vector<std::string>{"recover"},"clamped nonloop");
    p.advance("act",clip);
    check(p.done && p.events.empty(),"end holds without firing");
    p.advance("act",clip,1,true);
    check(!p.done && p.step==0 && p.events.size()==1,"explicit restart");
    p.advance("stun",{0,1,2,false,{}},8);
    check(p.events.empty() && p.name=="stun" && p.done,"interrupted marker discarded");
    clip.loop=true;
    p.advance("act",clip,13);
    check(p.cycle==2 && p.step==0 && p.events.size()==9 && p.events.back()=="ready","multiple loops");
    rejects([&]{p.advance("bad",{0,1,1,true,{{1,"late"}}});},"marker at exclusive end");
    rejects([&]{p.advance("bad",{0,3,0});},"zero frame duration");
    rejects([&]{p.advance("bad",clip,10000);},"unbounded clip advance");
    const Bounds2D room{0,0,1000,100};
    auto cam=follow2D({}, {30,0},{200,150},room);
    check(cam.center==Vec2(100,50),"room clamp and center small axis");
    cam=follow2D(cam,{105,60},{200,150},room,{.smooth=.5,.deadX=10});
    check(cam.center==Vec2(100,50),"dead zone");
    cam=follow2D(cam,{140,60},{200,150},room,{.smooth=.5,.deadX=10,.leadX=20});
    check(cam.center==Vec2(125,50),"smoothed anticipation");
    cam=follow2D(cam,{1200,60},{200,150},room,{.zoom=2,.snap=true});
    check(cam.center==Vec2(950,60) && cam.zoom==2,"jump to another room");
    UI ui;
    ui.gradient({2,3,20,10},Color(0),Color(1),true,11);
    check(ui.commands().size()==1 && ui.commands()[0].horizontal && ui.commands()[0].value==5 &&
          ui.commands()[0].endTint==Color(1),"gradient clamps corners and retains transparent stop");
    ui.line({1,2},{1,12},2,Color(1));
    check(std::abs(ui.commands().back().rotation-90)<.001f,"vertical line");
    ui.arc({8,12},15,70,-90,2,Color(1));
    check(ui.commands().back().rotation==25,"negative sector sweep");
    ui.arc({8,12},15,70,0,2,Color(1));
    check(ui.commands().size()==3,"empty arc");
    ui.text("abc",{0,0},16,Color(1),Align::Center,3);
    check(ui.commands().back().tracking==3,"tracking in logical screen pixels");
    ui.clear();
    ui.sprite("atlas",{0,0,32,32},3,2,2,true);
    auto uv=ui.commands().front().uv;
    check(uv.x==1 && uv.y==.5f && uv.w==-.5f && uv.h==.5f,"flipped subimage");
    rejects([&]{ui.sprite("atlas",{},4,2,2);},"out of bounds atlas");
    rejects([&]{ui.sprite("atlas",{},0,2,2,false,Color(1),0,false,-.1f);},"invalid sprite flash");
    rejects([&]{ui.image("atlas",{},Color(1),0,{},1.1f);},"invalid image flash");
    const Light2D lamp{{10,20},{48,32},hex("#ffeebc"),1.1f};
    ui.light2D(hex("#484098"),{lamp});
    ui.light2D(hex("#456088"),{lamp,lamp});
    check(ui.commands().back().kind==UI::Command::Lighting && ui.commands().back().firstLight==1 &&
          ui.commands().back().lightCount==2 && ui.light(2).radius==Vec2(48,32),"ordered light layers");
    rejects([&]{ui.light2D(Color(1),std::vector<Light2D>(13));},"too many lights");
    rejects([&]{ui.light2D(Color(1),{{{0,0},{4,0}}});},"zero light radius");
    rejects([&]{ui.light2D(Color(1),{{{0,0},{1,1},Color(1),5}});},"invalid light strength");
    rejects([&]{ui.light2D(Color(2),{});},"invalid ambient level");
    check(ui.commands().size()==3,"invalid lights changed the batch");
    ui.clear();
    ui.light2D(Color(1),{lamp});
    check(ui.commands().front().firstLight==0,"previous light list leaked");
}

void trackTests() {
    const auto steps=Json::parse(R"([
        {"op":"key","key":"UP","down":true},
        {"op":"mouse","button":"LEFT","x":100,"y":50,"down":true},
        {"op":"mouse","x":116,"y":62,"wheel":-1.5},
        {"op":"pad","player":2,"buttons":["RB"],"left":[0.2,0.3]},
        {"op":"tap","key":"Q"},
        {"op":"advance","frames":10000},
        {"op":"key","key":"UP","down":false},
        {"op":"key","key":"UP","down":true},
        {"op":"step","frames":1},
        {"op":"clear"},
        {"op":"advance","frames":2}
    ])");
    InputTrack track(steps);
    const auto& input=track.input();
    check(!input.held("UP") && track.frame()==0 && track.duration()==10005,"input duration");
    check(track.step() && input.pressed("Q") && input.held("UP") && input.pressed("PAD2:RB") &&
          input.gamepad(2).left==Vec2(.2f,.3f) && input.drag()==Vec2(16,12) && input.wheel==-1.5f,"sample input");
    const auto first=track.snapshot();
    check(first["pressed"]["MOUSE:LEFT"] && first["held"]["PAD2:RB"],"virtual button names");
    check(track.step() && input.released("Q") && !input.pressed("UP") && input.drag()==Vec2(0),"second tap tick");
    track.seek(10002);
    check(!input.released("Q") && input.held("UP") && input.mouseHeld() && input.wheel==0,"constant span");
    check(track.step() && input.pressed("UP") && input.released("UP"),"coincident input edges");
    check(track.step() && !input.gamepad(2).connected && input.cancelled(),"playback cancellation");
    check(track.step() && !input.cancelled() && !track.step() && track.snapshot()["ended"],"neutral on end");
    track.seek(1);
    check(track.snapshot()==first,"seek reproduces initial edges");
    track.seek(10003);
    const auto j=track.snapshot();
    check(j["pressed"]["UP"] && j["released"]["UP"] && !input.released("Q"),"seek across simultaneous edges");
    rejects([&]{track.seek(10006);},"beyond clip");
    rejects([&]{track.slice(2,2);},"empty slice");
    rejects([&]{track.slice(0,10006);},"beyond source");
    InputTrack tail(track.slice(1,4));
    check(tail.duration()==3 && tail.input().held("Q") && tail.input().mouseHeld() &&
          !tail.input().pressed("Q") && tail.input().drag()==Vec2(0),"cut inside a tap");
    check(tail.step() && tail.input().released("Q") && !tail.input().pressed("UP"),"first slice tick");
    const InputTrack original(Json::parse(R"([
        {"op":"key","key":"PAD2:A","down":true},
        {"op":"pad","player":2,"rt":0.8,"buttons":["A"]},
        {"op":"mouse","x":14,"y":17,"button":"LEFT","down":true},
        {"op":"advance","frames":2},
        {"op":"pad","player":2,"rt":0.5,"buttons":["A"]},
        {"op":"advance","frames":3},
        {"op":"pad","player":2,"rt":0.5},
        {"op":"mouse","x":18,"y":10},
        {"op":"advance","frames":1},
        {"op":"key","key":"PAD2:A","down":false},
        {"op":"pad","player":2,"rt":0.1},
        {"op":"step","frames":2},
        {"op":"clear"},
        {"op":"advance","frames":1}
    ])"));
    const auto recording=original.slice(5,9);
    InputTrack cut(recording);
    const auto initial=cut.snapshot();
    check(original.frame()==0 && cut.size()==InputTrack::commandCount(recording) &&
          cut.input().held("PAD2:RT") && cut.input().held("PAD2:A") && initial["pressed"].empty() &&
          cut.input().mouse==Vec2(14,17),"slice preserves pads and trigger hysteresis");
    check(cut.step() && !cut.input().released("PAD2:A") && cut.input().drag()==Vec2(4,-7),"slice source overlap");
    check(cut.step() && cut.input().released("PAD2:A") && cut.input().released("PAD2:RT"),"slice release");
    cut.seek(4);
    check(cut.input().cancelled() && !cut.step(),"slice end");
    cut.seek(0);
    check(cut.snapshot()==initial,"slice baseline survives rewind");
    InputTrack nested(cut.slice(1,3));
    check(nested.step() && nested.input().released("PAD2:A") && nested.input().released("PAD2:RT"),"slice a slice");
    for (const auto& text:{R"([{"op":"set"},{"op":"tap","key":"W"}])",
                          R"({"initial":{},"steps":[{"op":"tap","key":"Q"}]})",
                          R"({"initial":[{"op":"tap","key":"X"}],"steps":[{"op":"tap","key":"Q"}]})",
                          R"({"initial":[{"op":"advance","frames":1}],"steps":[{"op":"tap","key":"Q"}]})",
                          R"({"initial":[{"op":"pad","player":5}],"steps":[{"op":"tap","key":"Q"}]})",
                          R"([{"op":"scene"},{"op":"tap","key":"W"}])",
                          R"([{"op":"advance","frames":-1}])",
                          R"([{"op":"advance","frames":2.2}])",
                          R"([{"op":"advance","frames":10000000},{"op":"tap","key":"W"}])",
                          R"([{"op":"pad","left":[1,2]},{"op":"tap","key":"W"}])"})
        rejects([&]{InputTrack invalid(Json::parse(text));},"invalid controller script");
}
void menuTests() {
    trackTests();
    Input keys;
    MenuItem rows[]={{"start",{10,20,40,12}},{"locked",{10,32,40,12},false},{"quit",{10,44,40,12}}};
    MenuCursor cursor;
    auto tick=[&] {
        const auto e=cursor.poll(keys,rows);
        keys.endFrame();
        return e;
    };
    check(tick().changed && cursor.focus=="start","menu initial focus");
    keys.key("DOWN",true);
    check(tick().changed && cursor.focus=="quit","menu skips disabled");
    for (int i=0;i<21;++i) check(!tick().changed,"menu repeat delay");
    check(tick().changed && cursor.focus=="start","menu held wrap");
    for (int i=0;i<5;++i) check(!tick().changed,"menu repeat interval");
    check(tick().changed && cursor.focus=="quit","menu held second repeat");
    keys.key("DOWN",false);
    keys.key("A",true); keys.key("A",false);
    check(tick().adjust==-1 && !tick().adjust,"horizontal tap");
    keys.move({20,24}); keys.button("LEFT",true); keys.button("LEFT",false); keys.move({20,49});
    const auto hit=tick();
    check(hit.clicked && hit.accepted && cursor.focus=="start","menu press location before drag");
    keys.move({20,37}); keys.button("LEFT",true); keys.button("LEFT",false);
    check(!tick().accepted && cursor.focus=="start","menu disabled clicks");
    keys.move({20,51});
    check(tick().changed && cursor.focus=="quit","menu pointer hover");
    keys.scroll(1);
    check(tick().changed && cursor.focus=="start" && !tick().changed,"wheel owns focus");
    keys.key("ENTER",true); keys.key("ENTER",false);
    check(tick().accepted && !tick().accepted,"activation only once on down edge");
    keys.key("DOWN",true); keys.clear();
    check(!tick().changed,"menu cancelled on blur");
    keys.key("ESCAPE",true);
    check(cursor.poll(keys,{}).back && cursor.focus.empty(),"empty menu permits back");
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
    const auto& down = k.mousePresses();
    check(down.size() == 3 && down[0].position == Vec2(11, 8) && down[1].position == Vec2(10, 8) &&
              down[2].button == "RIGHT",
          "ordered press coordinates are independent of the current cursor");
    k.endFrame();
    check(k.mousePresses().empty(), "a press is consumed by one update");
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
        prefabTests();
        worldTests(); interactionTests(); gamepadTests(); physicsTests(); sleepingBodyTests(); bodyReplacementTests();
        collision3DTests();
        mesh3DTests();
        dynamics3DTests();
        joint3DTests();
        motionContactTests();
        character3DTests();
        buoyancy3DTests();
        footing3DTests();
        navigation3DTests();
        clusterTests();
        platformTests(); sequenceTests(); socketTests(); motionTests(); menuTests();
        assetTests();
        runtimeTests();
        dataReloadTests();
        mediaReloadTests();
        arrivalTests();
        cellStreamTests();
        scriptTests();
        std::cout << Json{{"ok",true},{"checks",checks}}.dump() << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << Json{{"ok",false},{"check",checks},{"error",e.what()}}.dump() << '\n';
        return 1;
    }
}
