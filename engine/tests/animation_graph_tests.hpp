#pragma once
#include "foot_lock_tests.hpp"
#include "inertial_tests.hpp"
#include "reaction_tests.hpp"
#include "ragdoll_tests.hpp"
#include "contact_fit_tests.hpp"
#include "motion_matching_tests.hpp"

void graphRootTests(Context& c, Mesh& mesh) {
    const AnimationGraph3D graph(c, mesh.model, Json::parse(R"({
      "initial":"curve","inputs":{"go":false},
      "states":{"curve":{"clip":"turn","events":[{"name":"stale","phase":0.25}]},"line":{"clip":"straight"}},
      "transitions":[{"name":"go","from":"curve","to":"line","when":{"go":true},"fade":0.5}]
    })"));
    const auto turn = graph.step(c, mesh, Json::object(), .125);
    const auto line = graph.step(c, mesh, {{"go", true}}, .25);
    check(turn.hasRootMotion && turn.yawDelta == 11.25 && line.hasRootMotion && line.yawDelta == 0 &&
              line.rootDelta == Vec3(0, 0, .5f) && line.fadeWeight == .5f && line.events.empty(),
          "a continuing source contributes pose but never duplicate root travel or events");
    const auto frozen = graph.step(c, mesh, Json::object(), 0);
    check(frozen.phase == line.phase && frozen.rootDelta == Vec3(0) && !frozen.entered,
          "zero duration does not repeat root motion or transition pulses");

    const AnimationGraph3D gated(c, mesh.model, Json::parse(R"({
      "initial":"curve","inputs":{"go":true},
      "states":{"curve":{"clip":"turn"},"line":{"clip":"straight","events":[
        {"name":"early","phase":0.125},{"name":"meet","phase":0.25},{"name":"full","phase":0.5}]}},
      "transitions":[
        {"name":"go","from":"curve","to":"line","when":{"go":true},"fade":0.5,"minEventWeight":0.5,"blend":"inertial"},
        {"name":"hidden","from":"line","to":"curve","on":"early"}
      ]
    })"));
    const auto full = gated.step(c, mesh, Json::object(), .5);
    check(full.suppressedEvents == 1 && full.events.size() == 2 && full.events[0].name == "meet" &&
              full.events[1].name == "full" && full.rootDelta == Vec3(0, 0, 1),
          "threshold at the precise substep accepts ties even on the final frame of a fade");
    AnimationGraph3D::reset(mesh);
    const auto early = gated.step(c, mesh, Json::object(), .125);
    const auto meet = gated.step(c, mesh, Json::object(), .125);
    check(early.suppressedEvents == 1 && early.events.empty() && meet.state == "line" && meet.events.size() == 1 &&
              meet.events.front().name == "meet",
          "suppressed markers cannot trigger transitions and do not queue for a later step");

    const AnimationGraph3D planted(c, mesh.model, Json::parse(R"({
      "initial":"air","inputs":{"ground":false,"plant":0.125},
      "states":{
        "air":{"clip":"turn","rate":0,"phase":"plant"},
        "run":{"clip":"straight","phase":"plant","events":[{"name":"foot","phase":0.5}]}
      },
      "transitions":[
        {"name":"land","from":"air","to":"run","when":{"ground":true},"entry":"resume"},
        {"name":"jump","from":"run","to":"air","when":{"ground":false},"entry":"sync"}
      ]
    })"));
    check(planted.step(c, mesh, {{"plant", .25}}, 0).phase == .25, "initial phase accepts a numeric input");
    try {
        planted.step(c, mesh, {{"ground", true}, {"plant", -1}}, .125);
        check(false, "an out-of-range phase was accepted at entry");
    } catch (const std::invalid_argument& e) {
        check(std::string_view(e.what()).find("states.run.phase") != std::string_view::npos,
              "entry phase errors identify their state");
    }
    const auto land = planted.step(c, mesh, {{"ground", true}, {"plant", .375}}, .125);
    check(land.lastTransition && land.lastTransition->startPhase == .375 && land.phase == .5 &&
              land.events.size() == 1 && land.rootDelta == Vec3(0, 0, .25f),
          "first resume starts at the supplied foot phase without emitting the skipped travel");
    const auto run = planted.step(c, mesh, {{"ground", true}, {"plant", 0}}, .125);
    const auto jump = planted.step(c, mesh, {{"plant", .125}}, .125);
    const auto resume = planted.step(c, mesh, {{"ground", true}, {"plant", 1}}, .125);
    check(run.phase == .625 && jump.phase == .625 && resume.phase == .75 && resume.events.empty(),
          "changing the phase input does not seek ongoing, synced, or bookmarked states");
}

void graphMorphTests(Context& c, Mesh& mesh) {
    auto config = Json::parse(R"({
      "initial":"rest","inputs":{"active":false},
      "states":{"rest":{"clip":"flare","phase":0.5,"rate":0},"active":{"clip":"spark","phase":0.5,"rate":0}},
      "transitions":[{"name":"engage","from":"rest","to":"active","when":{"active":true},"fade":1},
                     {"name":"release","from":"active","to":"rest","when":{"active":false},"fade":1}]
    })");
    const AnimationGraph3D graph(c, mesh.model, config);
    const auto eye = [&] { return c.morph3D("a", "Eye", "Smile"); };
    graph.step(c, mesh, {{"active", true}}, .5);
    check(std::abs(eye() - .65f) < 1.e-5f, "shape weights blend alongside graph joints");
    mesh.morph3D("Eye", "Smile", .9f);
    graph.step(c, mesh, Json::object(), .5);
    check(eye() == .9f, "explicit facial controls survive an interrupted graph transition");
    mesh.morph3D("Eye", "Smile", std::nullopt);
    check(std::abs(eye() - .575f) < 1.e-5f, "interruption captured base shapes before explicit overrides");
    graph.step(c, mesh, Json::object(), .5);
    check(std::abs(eye() - .5f) < 1.e-5f, "stationary target invalidates socket cache on fade completion");
    config["transitions"][1]["blend"] = "inertial";
    const AnimationGraph3D inertial(c, mesh.model, config);
    inertial.step(c, mesh, Json::object());
    inertial.step(c, mesh, {{"active", true}}, .25);
    const float start = eye();
    mesh.morph3D("Eye", "Smile", .9f);
    inertial.step(c, mesh, Json::object(), .01);
    check(eye() == .9f, "face control overrides inertial graph output");
    mesh.morph3D("Eye", "Smile", std::nullopt);
    check(eye() > start && eye() < start + .002f, "releasing a face control reveals the uninterrupted base velocity");
    mesh.play("hold");
}

void graphErrors(const Context& c, const Mesh& mesh, const Json& valid) {
    const auto error = [&](const char* field, Json value, std::string_view where, std::string_view why) {
        auto data = valid;
        data[Json::json_pointer(field)] = std::move(value);
        try {
            AnimationGraph3D invalid(c, mesh.model, data);
        } catch (const std::exception& e) {
            const std::string_view message(e.what());
            check(message.find(mesh.model) != message.npos && message.find(where) != message.npos &&
                      message.find(why) != message.npos,
                  "graph compile errors identify model, location and cause");
            return;
        }
        check(false, "invalid graph accepted");
    };
    error("/initial", "gone", "initial", "gone");
    error("/states/air/clip", "not_a_clip", "states.air", "not_a_clip");
    error("/states/air/rate", "grounded", "states.air", "numeric");
    error("/states/air/phase", "grounded", "states.air", "numeric");
    error("/states/air/phase", 1.1, "states.air", "[0,1]");
    error("/states/gait/speed", "velocity", "states.gait", "velocity");
    error("/states/gait/motion", "assets/../other.json", "states.gait", "../other.json");
    error("/states/gait/motion", "assets/missing.json", "states.gait", "assets/missing.json");
    error("/transitions/0/fade", -1, "transitions[0]", "fade");
    error("/transitions/0/blend", "inertia", "takeoff", "blend");
    error("/transitions/0/blend", 1, "takeoff", "blend");
    error("/transitions/4/blend", "inertial", "recover", "positive fade");
    error("/transitions/0/minEventWeight", 1.1, "takeoff", "minEventWeight");
    error("/transitions/0/when/grounded", 0, "takeoff", "boolean");
    error("/transitions/1/name", "takeoff", "transitions[1]", "duplicate");
    error("/transitions/2/when/speed", {{"gt", 3}, {"lte", 3}}, "when.speed", "empty");
    error("/transitions/2/when/speed", {{"above", 1}}, "when.speed", "above");
    error("/transitions/3/on", "missed", "counter", "missed");
    error("/transitions/4/from", "air", "recover", "loop");
    error("/transitions/4/entry", "restart", "recover", "entry");
    error("/transitions/4/extra", true, "recover", "extra");
}

void graphScriptTests(Context& c, const fs::path& root, Json data) {
    data["transitions"][0]["blend"] = "inertial";
    constexpr auto file = "assets/scripts/graph.lua";
    const std::string source = R"lua(
        local asset="assets/actor.graph.json"
        return {
          update=function(c)
            if c.frozen then
              local paused=c.animationGraph3D("a",asset,{grounded=true})
              assert(paused.state=="air" and not paused.entered and paused.fadeWeight==0.5)
              assert(not paused.lastTransition.inputs.grounded and #paused.events==0)
              return
            end
            assert(c.animationGraph3D("a")==nil)
            local a=c.animationGraph3D("a",asset,{grounded=false},0.1)
            assert(a.entered and a.state=="air" and a.lastTransition.rule=="takeoff")
            assert(a.lastTransition.blend=="inertial")
            local turn=c.constraint3D("a",1,{type="rotate",node="spine_01",target={0,-18,0}})
            assert(turn.type=="rotate" and turn.target[2]==-18)
            c.constraint3D("a",1,false)
            assert(a.fadeWeight==0.5 and a.clip=="Jump_Loop" and not a.lastTransition.inputs.grounded)
            local b=c.animationGraph3D("b",asset)
            assert(b.state=="gait" and b.weight>0.4 and not b.lastTransition)
            local hit=c.animationGraph3D("b",asset,{jab=true},{seconds=0.25,output="events"})
            local snap=c.animationGraph3D("b")
            assert(snap.state=="attack" and #hit==1 and hit[1].name=="impact" and hit[1].tag=="hand_r")
            assert(snap.lastTransition.blend=="crossfade")
            assert(hit[1].phase==snap.events[1].phase and hit[1].fraction==snap.events[1].fraction)
            assert(c.animationGraph3D("b",asset,{block=true},{seconds=0.025,output="pose"})==nil)
            local guard=c.animationGraph3D("b")
            assert(guard.state=="guard" and guard.lastTransition.event.name=="impact")
            assert(guard.elapsed==0.025 and guard.fadeWeight==0.15625)
            assert(#c.animationGraph3D("b",asset,nil,{output="events"})==0)
            local next=c.animationGraph3D("b",asset,nil,{output="full",seconds=0})
            assert(next.elapsed==0.025+1/60 and next.state=="guard")
            c.state.latest=c.animationGraph3D("a")
            c.animationGraph3D("b",false)
            assert(c.animationGraph3D("b")==nil)
          end,
          draw=function(c)
            assert(c.animationGraph3D("a").phase==c.state.latest.phase)
          end
        }
    )lua";
    writeJsonFile(root / "assets/actor.graph.json", data);
    writeBytes(root / file, Bytes(source.begin(), source.end()));
    Assets assets({root});
    Script script(assets, file);
    script.call("update", c);
    script.call("draw", c);
    c.frozen = true;
    script.call("update", c);
    c.frozen = false;
    auto& mesh = *c.world.get("a").mesh;
    check(AnimationGraph3D::inspect(mesh)->elapsed == .1 && !AnimationGraph3D::inspect(*c.world.get("b").mesh),
          "Lua inspection, reset and frozen ticks isolate actor histories");
#ifdef IFSCAPE_DEV
    animation::Sockets cache;
    Json args{{"id", "a"}};
    const auto sample = [&] { return playtest::sampleMotion(args, assets, cache, c.world, false, nullptr); };
    check(sample().at("graph") == c.state.at("latest"), "observer and Lua read identical playback evidence");
    args["settings"] = {{"animation", "Jog"}};
    check(!sample().contains("graph") && AnimationGraph3D::inspect(mesh)->state == "air",
          "a manual preview detaches only the observer copy of the mesh");
#endif
    const std::string denied = R"(return {update=function() end,draw=function(c) c.animationGraph3D("a",false) end})";
    constexpr auto checkPath = "assets/scripts/denied.lua";
    writeBytes(root / checkPath, Bytes(denied.begin(), denied.end()));
    Script readOnly(assets, checkPath);
    rejects([&] { readOnly.call("draw", c); }, "draw cannot reset or advance a graph");
    for (const auto* options : {"{output='event'}", "{output=false}", "{seconds=true}", "{seconds=-1}", "{mode=1}"}) {
        const auto bad =
            std::string(R"(return {update=function(c) c.animationGraph3D("b","assets/actor.graph.json",nil,)") +
            options + ") end}";
        writeBytes(root / checkPath, Bytes(bad.begin(), bad.end()));
        Assets testAssets({root});
        Script invalid(testAssets, checkPath);
        rejects([&] { invalid.call("update", c); }, "invalid graph tick options are rejected");
        check(!AnimationGraph3D::inspect(*c.world.get("b").mesh), "invalid output selection cannot advance playback");
    }
}

void rotationControlTests(Context& c) {
    auto& entity = c.world.create("rotation");
    entity.position = {2, 1, -3};
    entity.rotation.y = 57;
    auto& mesh = entity.mesh.emplace();
    mesh.model = "assets/models/actor.glb";
    mesh.play("Idle_Loop");
    const auto position = [&](const char* node) {
        return c.world.localPoint("rotation", Vec3(c.socket("rotation", node)[3]));
    };
    auto& control = mesh.constraints.emplace_back();
    control.type = "rotate";
    control.node = "spine_01";
    const auto pivot = position("spine_01"), hand = position("hand_r"), foot = position("foot_l");
    control.target = {-90, 0, 0};
    control.limit = 30;
    control.weight = .5f;
    const auto expected = pivot + glm::angleAxis(glm::radians(-15.f), Vec3(1, 0, 0)) * (hand - pivot);
    check(glm::length(position("hand_r") - expected) < .00001f && position("foot_l") == foot,
          "model-space rotation caps before weighting and moves only descendants");
    control.target = Vec3(0);
    check(position("hand_r") == hand, "zero rotation restores the current sampled frame");
    control.target.x = INFINITY;
    rejects([&] { control.validate(); }, "non-finite rotation vectors fail early");
    c.world.destroy("rotation");
}

void animationGraphTests() {
    const auto root = pathFromUtf8(TEST_OUTPUT) / "graph";
    const auto sample = pathFromUtf8(TEST_FIXTURES).parent_path().parent_path() / "templates/locomotion/assets";
    for (const auto* file : {"models/actor.glb", "gait.motion.json", "actor.ragdoll.json"})
        writeBytes(root / "assets" / file, readBytes(sample / file));
    writeJsonFile(root / "game.json",
                  Json::parse(R"({"id":"graph","width":320,"height":180,"scene":"scenes/main.json"})"));
    writeJsonFile(root / "scenes/main.json", Json::parse(R"({"name":"graph","entities":[
      {"id":"a","mesh":{"model":"assets/models/actor.glb"}},
      {"id":"b","mesh":{"model":"assets/models/actor.glb"}}]})"));
    Runtime app({root}, {}, true);
    app.start();
    auto& c = app.context();
    rotationControlTests(c);
    reactionTests(c, root);
    ragdollTests(c, root);
    contactFitTests(c, root);
    motionMatchingTests(c, root);
    footLockReplay(c);
    inertialReplay(c, root);
    auto& a = *c.world.get("a").mesh;
    auto& b = *c.world.get("b").mesh;
    const auto data = Json::parse(R"({
      "inputs":{"grounded":true,"speed":3.4,"travel":0,"jab":false,"block":false},
      "initial":"gait",
      "states":{
        "gait":{"motion":"assets/gait.motion.json","speed":"speed","distance":"travel"},
        "air":{"clip":"Jump_Loop"},
        "attack":{"clip":"Punch_Jab","loop":false,"events":[
          {"name":"impact","phase":0.25,"tag":"hand_r"},{"name":"end","phase":1}]},
        "guard":{"motion":{"clips":[{"clip":"Walk","speed":1},{"clip":"Jog","speed":5}]},"speed":"speed"}
      },
      "transitions":[
        {"name":"takeoff","from":"*","to":"air","when":{"grounded":false},"fade":0.2},
        {"name":"land","from":"air","to":"gait","entry":"resume","when":{"grounded":true},"fade":0.2},
        {"name":"jab","from":"gait","to":"attack","when":{"jab":true,"speed":{"gte":1,"lt":8}},"fade":0.1},
        {"name":"counter","from":"attack","to":"guard","on":"impact","when":{"block":true},"entry":"sync","fade":0.1,"interruptible":false},
        {"name":"recover","from":"attack","to":"gait","finished":true,"entry":"resume","fade":0},
        {"name":"release","from":"guard","to":"gait","after":0.1,"entry":"sync","fade":0.18}
      ]
    })");
    graphErrors(c, a, data);
    inertialEdgeTests(c, data);
    const AnimationGraph3D graph(c, a.model, data);
    const auto air = Json{{"grounded", false}, {"jab", true}};
    const auto empty = Json::object();
    const auto still = graph.step(c, a, air, 0);
    check(!still.entered && still.phase == 0 && still.state == "gait" && still.stride > 3,
          "seek initializes the graph without consuming a control pulse");
    const auto walk = graph.step(c, a, {{"travel", .47 * still.stride}});
    check(!a.graph->history, "ordinary graphs never allocate inertial history");
    check(walk.entered && walk.phase > .45 && walk.phase < .5 && walk.events.empty() && !walk.lastTransition,
          "blended gait approaches next support marker");
    auto& overlay = a.layers.emplace_back();
    overlay.animation = "Punch_Jab";
    overlay.root = "spine_01";
    overlay.weight = .43f;
    overlay.time = .3f;
    overlay.speed = 0;
    const auto jump = graph.step(c, a, air, .1);
    check(jump.entered && jump.state == "air" && jump.lastTransition->rule == "takeoff" &&
              jump.lastTransition->inputs == Json{{"grounded", false}} && jump.fadeWeight == .5f &&
              !jump.lastTransition->interrupted && jump.events.empty(),
          "first matching rule owns the incoming pose and trigger evidence");
    const auto observe = [&] {
        return std::array{Vec3(c.socket("a", "hand_l")[3]), Vec3(c.socket("a", "hand_r")[3]),
                          Vec3(c.socket("a", "foot_l")[3]), Vec3(c.socket("a", "foot_r")[3])};
    };
    const auto previous = observe();
    b = a; // A rewind checkpoint must survive independent ticks and interruptions.
    const auto land = graph.step(c, a, empty, 1.e-5);
    check(land.state == "gait" && land.lastTransition->interrupted && land.lastTransition->rule == "land" &&
              land.lastTransition->fromSeconds == .1 && land.phase == walk.phase && land.fadeWeight < 1.e-6,
          "landing interrupts a moving source and resumes the saved distance phase");
    const auto landed = observe();
    for (size_t i = 0; i < landed.size(); ++i)
        check(glm::length(previous[i] - landed[i]) < 5.e-5f, "no limb pop or double-applied upper-body overlay");
    check(AnimationGraph3D::inspect(b)->state == "air" && AnimationGraph3D::inspect(b)->fadeWeight == .5f,
          "mesh checkpoint owns independent graph state");
    graph.step(c, b, empty, 1.e-5);
    check(c.socket("a", "foot_l") == c.socket("b", "foot_l"), "replaying interruption reproduces exact socket pose");
    graph.step(c, a, empty, .1);
    const auto halfway = observe();
    check(glm::length(halfway[2] - landed[2]) > .01f, "socket cache observes a fade with frozen target clock");
    const auto step = graph.step(c, a, {{"travel", .06 * still.stride}}, .1);
    check(step.fadeWeight == 1 && step.events.size() == 1 && step.events.front().tag == "ball_r" &&
              step.lastTransition->rule == "land" && !step.entered,
          "one right contact after interrupted landing");

    const auto strike = graph.step(c, a, {{"jab", true}}, .25);
    check(strike.state == "attack" && strike.events.size() == 1 && strike.events.front().name == "impact" &&
              strike.lastTransition->inputs.at("speed") == 3.4 && strike.lastTransition->inputs.at("jab") == true,
          "one-shot marker and bound comparisons include effective default inputs");
    const auto pause = graph.step(c, a, air, 0);
    check(pause.state == "attack" && pause.phase == strike.phase && pause.events.empty() && !pause.entered,
          "paused playback consumes neither a transition nor a marker");
    b = a;
    const auto guard = graph.step(c, a, {{"block", true}}, .025);
    check(guard.state == "guard" && guard.lastTransition->event->tag == "hand_r" &&
              guard.lastTransition->startPhase == strike.phase && guard.fadeWeight == .15625f,
          "marker-gated cancel syncs to the phase that emitted the event");
    check(graph.step(c, a, air, .075).state == "guard", "a locked fade cannot be interrupted");
    const auto release = graph.step(c, a, empty, .09);
    check(release.state == "gait" && release.fadeWeight == .5f && a.blendWeight > .4f && a.blendWeight < .6f,
          "timed release mixes two independently blended players");
    const auto end = graph.step(c, b, empty, 1);
    check(end.finished && end.events.size() == 1 && end.events.front().name == "end",
          "one-shot endpoint marker survives before completion rule");
    const auto recovered = graph.step(c, b, empty);
    check(recovered.state == "gait" && recovered.phase == step.phase && recovered.lastTransition->finished &&
              recovered.fadeWeight == 1,
          "instant recovery restores the original gait bookmark");
    rejects([&] { graph.step(c, a, {{"speed", false}}); }, "graph input types");
    rejects([&] { graph.step(c, a, {{"typo", 0}}); }, "unknown graph input");
    rejects([&] { graph.step(c, a, {{"travel", -1}}); }, "invalid travel during transition");
    check(AnimationGraph3D::inspect(a)->elapsed == release.elapsed && AnimationGraph3D::inspect(a)->fadeWeight == .5f,
          "failed ticks preserve graph, pose and bookmarks");
    a.play("Walk");
    b.crossFade("Jog", .2f);
    check(!AnimationGraph3D::inspect(a) && !AnimationGraph3D::inspect(b), "independent animation releases graph state");
    graphScriptTests(c, root, data);
}
