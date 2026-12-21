#pragma once
#include "motion_warp_tests.hpp"

void rootMotionTests(Context& c, const fs::path& root) {
    auto doc = Json::parse(R"({
        "asset":{"version":"2.0"},"nodes":[{"name":"root","children":[1]},{"name":"guide"}],
        "buffers":[{"uri":"motion.bin","byteLength":32}],
        "bufferViews":[{"buffer":0,"byteLength":8},{"buffer":0,"byteOffset":8,"byteLength":24}],
        "accessors":[{"bufferView":0,"componentType":5126,"count":2,"type":"SCALAR"},
                     {"bufferView":1,"componentType":5126,"count":2,"type":"VEC3"}],
        "animations":[{"name":"turn","samplers":[{"input":0,"output":1}],
            "channels":[{"sampler":0,"target":{"node":0,"path":"translation"}}],
            "extras":{"note":"curve","ifscapeRootMotion":{"version":1,"node":"root",
                       "keys":[[0,0,0,0],[0.5,1,0,45],[1,1,1,90]]}}}]
    })");
    auto& clips = doc["animations"];
    auto straight = clips[0];
    straight["name"] = "straight";
    straight["extras"]["ifscapeRootMotion"]["keys"] = {{0, 0, 0, 0}, {1, 0, 2, 0}};
    clips.push_back(straight);
    auto coast = straight;
    coast["name"] = "coast";
    coast["extras"]["ifscapeRootMotion"]["keys"] = {{0, 0, 0, 0}, {.25, 0, 0, 0}, {.75, 0, 2, 0}, {1, 0, 2, 0}};
    clips.push_back(coast);
    auto spin = straight;
    spin["name"] = "spin";
    spin["extras"]["ifscapeRootMotion"]["keys"] = {{0, 0, 0, 0}, {1, 0, 0, 180}};
    clips.push_back(spin);
    auto climb = straight;
    climb["name"] = "climb";
    climb["channels"][0]["target"]["node"] = 1;
    auto& height = climb["extras"]["ifscapeRootMotion"];
    height["version"] = 2;
    height["keys"] = {{0, 0, 0, 0, 0}, {.2, 0, 0, 0, 0}, {.8, 0, 2.4, 0, 0}, {1, 0, 2.4, 0, 0}};
    clips.push_back(climb);
    const float sample[] = {0, 1, 0, 1, 0, 0, 2, 0};
    writeBytes(root / "assets/motion.bin", {reinterpret_cast<const uint8_t*>(sample), sizeof sample});
    writeJsonFile(root / "assets/motion.gltf", doc);
    auto& mesh = c.world.create("driver").mesh.emplace();
    mesh.model = "assets/motion.gltf";
    const auto profile = Json::parse(R"({"clips":[{"clip":"turn"},{"clip":"straight","speed":2}]})");
    const AnimationPlayer3D player(c, mesh.model, profile);
    const auto two = player.step(mesh, {.seconds = 2});
    check(two.hasRootMotion && glm::length(two.rootDelta - Vec3(2, 0, 0)) < 1.e-5f && two.yawDelta == 180,
          "turn the second cycle into the new local frame");
    const auto rewind = player.step(mesh, {.rate = -1, .seconds = 1});
    check(glm::length(rewind.rootDelta - Vec3(1, 0, -1)) < 1.e-5f && rewind.yawDelta == -90,
          "reverse a cycle with the inverse rigid transform");
    const auto still = player.step(mesh, {.phase = .5, .speed = 1, .seconds = 0});
    check(still.rootDelta == Vec3(0) && still.yawDelta == 0 && c.socket("driver", "root")[3] == Vec4(0, 1.5, 0, 1),
          "changing speed during a seek retains vertical motion and causes no horizontal drift");
    auto shifted = profile;
    shifted["clips"][0]["sync"] = Json::array({.75});
    const AnimationPlayer3D mix(c, mesh.model, shifted);
    const auto matrix = [](const AnimationFrame3D& frame) {
        return Transform{frame.rootDelta, {0, float(frame.yawDelta), 0}}.matrix();
    };
    const auto close = [](Mat4 a, Mat4 b) {
        for (int i = 0; i < 4; ++i)
            if (glm::length(a[i] - b[i]) > 2.e-5f)
                return false;
        return true;
    };
    const auto longStep = mix.step(mesh, {.phase = .18, .speed = .7, .seconds = 2.5});
    Mat4 together{1};
    double phase = .18;
    for (int i = 0; i < 150; ++i) {
        const auto small = mix.step(mesh, {.phase = phase, .speed = .7});
        together *= matrix(small);
        phase = small.phase;
    }
    check(close(together, matrix(longStep)), "mixed turning and offset cycles are independent of tick subdivision");
    const auto back = mix.step(mesh, {.phase = phase, .speed = .7, .rate = -1, .seconds = 2.5});
    check(close(together * matrix(back), Mat4(1)) && std::abs(back.phase - .18) < 1.e-9,
          "negative playback undoes the complete curved path");
    auto once = profile;
    once["loop"] = false;
    const AnimationPlayer3D single(c, mesh.model, once);
    const auto finish = single.step(mesh, {.speed = 2, .seconds = 3});
    check(finish.finished && finish.rootDelta == Vec3(0, 0, 2) &&
              single.step(mesh, {.phase = finish.phase, .speed = 2}).rootDelta == Vec3(0),
          "one-shot travel stops at the endpoint");
    graphRootTests(c, mesh);
    motionWarpTests(c, root, mesh);
    const AnimationPlayer3D ladder(c, mesh.model, Json::parse(R"({"clips":[{"clip":"climb"}]})"));
    const auto high = ladder.step(mesh, {.phase = .65, .seconds = 2.45});
    const auto low = ladder.step(mesh, {.phase = high.phase, .rate = -1, .seconds = 2.45});
    check(high.hasVerticalRootMotion && high.cycles == 3 && std::abs(high.rootDelta.y - 5.4f) < .00001f &&
              glm::length(low.rootDelta + high.rootDelta) < .00001f,
          "vertical root motion crosses and reverses multiple cycles");
    const AnimationPlayer3D mixRise(c, mesh.model,
                                    Json::parse(R"({"clips":[{"clip":"turn"},{"clip":"climb","speed":2}]})"));
    const auto angled = mixRise.step(mesh, {.speed = 1, .seconds = 1});
    check(angled.hasVerticalRootMotion && std::abs(angled.rootDelta.y - 1.2f) < .00001f && angled.yawDelta == 45 &&
              !mixRise.step(mesh, {.speed = 0}).hasVerticalRootMotion,
          "only contributing clips add vertical root deltas");
    const AnimationGraph3D graph(
        c, mesh.model, Json::parse(R"({"initial":"climb","states":{"climb":{"clip":"climb","loop":false}}})"));
    const auto halfway = graph.step(c, mesh, Json::object(), .5);
    check(halfway.hasVerticalRootMotion && std::abs(halfway.rootDelta.y - 1.2f) < .00001f &&
              glm::length(Vec3(c.socket("driver", "root")[3])) < .00001f,
          "graph forwards the rise while the in-place model remains at the controller");
    auto invalid = doc;
    invalid["animations"].back()["extras"]["ifscapeRootMotion"]["keys"][0][2] = 1;
    writeJsonFile(root / "assets/invalid-height.gltf", invalid);
    rejects([&] { AnimationPlayer3D bad(c, "assets/invalid-height.gltf", profile); },
            "height must start at the identity");
    clips[0]["extras"]["ifscapeRootMotion"]["keys"][1][0] = 1;
    writeJsonFile(root / "assets/invalid-motion.gltf", doc);
    rejects([&] { AnimationPlayer3D invalid(c, "assets/invalid-motion.gltf", profile); },
            "malformed root metadata rejected at runtime");
}

void animation3DTests() {
    const auto root = pathFromUtf8(TEST_OUTPUT) / "animation";
    writeJsonFile(root / "game.json",
                  Json::parse(R"({"id":"gait","width":320,"height":180,"scene":"scenes/main.json"})"));
    writeJsonFile(root / "scenes/main.json", Json::parse(R"({"name":"sync","entities":[
      {"id":"a","mesh":{"model":"assets/courier.glb"}},{"id":"b","mesh":{"model":"assets/courier.glb"}}]})"));
    writeBytes(root / "assets/courier.glb", readBytes(pathFromUtf8(TEST_FIXTURES) / "media/models/courier.glb"));
    auto profile = Json::parse(R"({
      "sync":[0,0.5],
      "clips":[{"clip":"idle","speed":0},{"clip":"run","speed":2,"sync":[0.8,0.3]},
               {"clip":"glide","speed":4,"sync":[0.15,0.72]}],
      "events":[{"phase":0.5,"name":"step","tag":"R","minSpeed":0.05},
                {"phase":0,"name":"step","tag":"L","minSpeed":0.05}]})");
    writeJsonFile(root / "assets/gait.motion.json", profile);
    Runtime app({root}, {}, true);
    app.start();
    auto& c = app.context();
    rootMotionTests(c, root);
    auto& a = *c.world.get("a").mesh;
    auto& b = *c.world.get("b").mesh;
    const AnimationPlayer3D player(c, a.model, profile);
    const auto near = [](double x, double y) { return std::abs(x - y) < 1.e-6; };
    a.layers.push_back({"chime", "Arm1"});
    a.crossFade("celebrate", .5f);
    const auto seek = player.step(a, {.phase = .5, .speed = 3, .seconds = 0});
    check(seek.events.empty() && a.animation == "run" && a.blendAnimation == "glide" && a.blendWeight == .5f &&
              near(a.time, .3 * .61) && near(a.blendTime, .72 * 1.44),
          "clip-specific anchors align, including across the source start");
    const auto arm = c.socket("a", "Arm1");
    const auto foot = c.socket("a", "Knee1");
    app.tick();
    check(a.layers.size() == 1 && a.layers.front().time == dt && a.fadeSeconds == 0 && c.socket("a", "Knee1") == foot &&
              c.socket("a", "Arm1") != arm,
          "the automatic clock advances independent overlays only");
    {
        const auto before = a.layers.front();
        player.syncLayers(a, 1, {.phase = .5, .speed = 2.5, .root = "Arm1", .modelSpaceRotation = true});
        check(a.layers.size() == 3 && a.layers[0] == before && a.layers[1].animation == "run" &&
                  near(a.layers[1].time, .3 * .61) && near(a.layers[2].time, .72 * 1.44) &&
                  a.layers[1].weight == 1 && a.layers[2].weight == .25f && a.layers[2].root == "Arm1" &&
                  a.layers[1].modelSpaceRotation && a.layers[2].modelSpaceRotation && a.layers[2].speed == 0 &&
                  c.socket("a", "Knee1") == foot && a.blendWeight == .5f,
              "a masked overlay changes mix without touching the stride, other layers or leg");
        player.syncLayers(a, 1, {.phase = 1, .speed = 2, .root = "Arm1"});
        const auto keep = a.layers;
        rejects([&] { player.syncLayers(a, 1, {.phase = NAN}); }, "invalid mask phase");
        rejects([&] { player.syncLayers(a, 2, {}); }, "do not replace half a pair");
        rejects([&] { player.syncLayers(a, 4, {}); }, "cannot skip slots");
        rejects([&] { player.syncLayers(a, 1, {.modelSpaceRotation = true}); }, "missing mask root");
        check(a.layers == keep && near(a.layers[1].time, .8 * .61) && a.layers[2].weight == 0,
              "wrapped phase, stale clip clears and failed edits have no side effects");
        player.syncLayers(a, 1, {.phase = .14, .speed = 3.25, .root = "Arm1", .enabled = false});
        check(a.layers[1].weight == 0 && a.layers[2].weight == 0, "disable both branch slots");
        a.layers.resize(1);
    }
    const double blendedStride = (2 * .61 + 4 * 1.44) / 2;
    {
        auto calibrated = profile;
        calibrated["clips"][0]["stance"] = {1, 1};
        rejects([&] { AnimationPlayer3D invalid(c, a.model, calibrated); }, "incomplete stance table");
        calibrated["clips"][1]["stance"] = {.5, .2};
        calibrated["clips"][2]["stance"] = {.28, .55};
        const AnimationPlayer3D measured(c, a.model, calibrated);
        const auto idle = measured.step(b, {.speed = 0, .distance = 0});
        const auto glide = measured.step(b, {.speed = 4, .distance = 0});
        check(idle.stance == std::vector<double>{1, 1} && near(glide.stance.at(0), .28 / .57 * .5) &&
                  near(glide.stance.at(1), .5 + .12 / .57 * .5),
              "idle, asymmetric support and toe-off beyond the cycle seam");
        const auto travel = measured.step(b, {.speed = 3, .distance = .12});
        const auto clock = measured.step(b, {.speed = 3});
        check(near(travel.stance.at(0), .5 * (1.22 * .5 + 5.76 * .28) / (1.22 * .5 + 5.76 * .57)) &&
                  near(clock.stance.at(0), .5 * (.5 + .28) / (.5 + .57)) && seek.stance.empty(),
              "common stance spans use stride-weighted marker distances only on a travel clock");
        calibrated["clips"][1]["stance"] = {.1};
        rejects([&] { AnimationPlayer3D invalid(c, a.model, calibrated); }, "missing second stance");
        calibrated["clips"][1]["stance"] = {1.001, .1};
        rejects([&] { AnimationPlayer3D invalid(c, a.model, calibrated); }, "overlong stance");
        calibrated["clips"][1]["stance"] = {.1, .2};
        writeJsonFile(root / "assets/stance.motion.json", calibrated);
    }
    const auto traveled = player.step(b, {.phase = .375, .speed = 3, .distance = seek.stride / 4});
    const double leftTravel = (2 * .61 * .5 + 4 * 1.44 * .57) / 2;
    check(near(seek.stride, blendedStride) && near(traveled.phase, .625) && traveled.events.size() == 1 &&
              near(traveled.events.front().fraction, leftTravel / blendedStride),
          "distance blends the stride lengths and crosses the stance within a step");
    const auto blocked = player.step(b, {.phase = traveled.phase, .speed = 4, .distance = 0});
    const auto returning =
        player.step(b, {.phase = blocked.phase, .speed = 4, .rate = -1, .distance = blocked.stride / 4});
    check(blocked.phase == traveled.phase && blocked.events.empty() && near(returning.phase, .375) &&
              near(blocked.stride, 4 * 1.44) && returning.events.size() == 1,
          "changing blend while blocked emits no extra step, reverse uses the new stride");
    check(player.step(b, {.speed = 0, .distance = 0}).phase > 0 &&
              player.step(b, {.speed = 3, .seconds = 0, .distance = 1}).phase == 0,
          "zero-stride idle breathes, a zero-time seek ignores distance");
    auto calibrated = profile;
    calibrated["clips"][1]["midStride"] = 3.8;
    const AnimationPlayer3D trained(c, a.model, calibrated);
    const auto multiple = trained.step(b, {.phase = .25, .speed = 3, .distance = 3.8 * 2.5});
    const auto undo = trained.step(b, {.phase = multiple.phase, .speed = 3, .rate = -1, .distance = 3.8 * 2.5});
    check(near(multiple.stride, 3.8) && multiple.cycles == 2 && multiple.events.size() == 5 && undo.cycles == -2 &&
              undo.events.size() == 5 && near(undo.phase, .25) &&
              near(trained.step(b, {.speed = 2, .distance = 0}).stride, 2 * .61),
          "calibrated midpoint preserves endpoints, marker timing and reversibility across cycles");
    calibrated["clips"][1]["midStride"] = .1;
    rejects([&] { AnimationPlayer3D invalid(c, a.model, calibrated); }, "excessive negative stride correction");
    calibrated["clips"][2]["midStride"] = 2;
    calibrated["clips"][1].erase("midStride");
    rejects([&] { AnimationPlayer3D invalid(c, a.model, calibrated); }, "midpoint without next clip");
    const auto forward = player.step(a, {.phase = .25, .speed = 3, .seconds = 2.25 * seek.duration});
    check(forward.cycles == 2 && forward.phase == .5 && forward.events.size() == 5 && forward.events[0].tag == "R" &&
              forward.events[1].tag == "L" && near(forward.events.front().fraction, 1. / 9) &&
              near(forward.events.back().fraction, 1),
          "all crossings in chronological order over multiple cycles");
    const auto reverse = player.step(b, {.phase = .5, .speed = 3, .rate = -1, .seconds = 1.5 * seek.duration});
    check(reverse.phase == 0 && reverse.cycles == -1 && reverse.events.size() == 3 && reverse.events[0].tag == "L" &&
              reverse.events[1].tag == "R" && reverse.events[2].tag == "L" &&
              near(reverse.events.front().fraction, 1. / 3) && near(b.time, .8 * .61) && a.time != b.time,
          "reverse excludes the start marker and includes the final marker without sharing actor state");
    check(player.step(b, {.speed = -1, .seconds = 5}).events.empty() && b.animation == "idle" &&
              b.blendAnimation.empty() && b.blendWeight == 0,
          "no idle footsteps or stale secondary clip");
    check(player.step(b, {.phase = .2, .speed = 20, .rate = 0}).phase == .2 && b.animation == "glide",
          "zero rate and speed beyond last sample");
    const auto one = Json::parse(R"({"loop":false,"clips":[{"clip":"chime"}],
        "events":[{"phase":1,"name":"recover"},{"phase":0.4,"name":"hit"},
                  {"phase":0.4,"name":"flash"},{"phase":0,"name":"ready"}]})");
    const AnimationPlayer3D attack(c, a.model, one);
    const auto hit = attack.step(a, {.seconds = 2});
    check(hit.finished && hit.phase == 1 && hit.cycles == 0 && hit.events.size() == 3 && hit.events[0].name == "hit" &&
              hit.events[1].name == "flash" && hit.events[2].name == "recover" &&
              near(hit.events[0].fraction, 1.12 * .4 / 2) && !a.loop && near(a.time, 1.12) &&
              attack.step(a, {.phase = 1}).events.empty(),
          "one-shot endpoint, substep time and stable ties");
    const auto rewind = attack.step(a, {.phase = 1, .rate = -2, .seconds = 1});
    check(rewind.finished && rewind.phase == 0 && rewind.events.size() == 3 && rewind.events.back().name == "ready",
          "one-shot reverse finishes once at zero");
    auto exact = profile;
    exact["events"] = Json::parse(R"([{"name":"mark","phase":0.2}])");
    const AnimationPlayer3D decimal(c, a.model, exact);
    const auto marked = decimal.step(a, {.speed = 3, .seconds = 1.2 * seek.duration});
    check(marked.phase == .2 && marked.events.size() == 2 &&
              decimal.step(a, {.phase = marked.phase, .speed = 3}).events.empty(),
          "non-binary event at a wrap does not fire twice");
    double phase = 0;
    size_t count = 0;
    for (int i = 0; i < 600; ++i) {
        const auto frame = player.step(a, {.phase = phase, .speed = 3, .seconds = seek.duration / 60});
        count += frame.events.size();
        phase = frame.phase;
    }
    check(count == 20 && phase == 0, "ten cycles of fixed steps keep both foot markers");

    const auto bad = [&](const char* pointer, Json value) {
        auto data = profile;
        data.at(Json::json_pointer(pointer)) = std::move(value);
        rejects([&] { AnimationPlayer3D invalid(c, a.model, data); }, "invalid animation profile");
    };
    bad("/clips/0/clip", "absent");
    bad("/clips/1/speed", 0);
    bad("/clips/1/sync", {0.25, 0.25});
    bad("/clips/2/sync", {0.4});
    bad("/events/0/phase", 1);
    bad("/events/1/name", "");
    bad("/sync", {0.2, 0.5});
    rejects([&] { player.step(a, {.seconds = -1}); }, "negative elapsed time");
    rejects([&] { player.step(a, {.speed = 2, .distance = -1}); }, "negative travel");
    rejects([&] { player.step(a, {.speed = 2, .distance = NAN}); }, "non-finite travel");
    rejects([&] { player.step(a, {.speed = 0, .distance = 1}); }, "travel without a stride");
    rejects([&] { player.step(a, {.rate = INFINITY}); }, "non-finite playback rate");
    rejects([&] { player.step(a, {.speed = 3, .seconds = 70 * seek.duration}); }, "cycle budget");
    auto flood = profile;
    flood["events"] = Json::array();
    for (int i = 0; i < 128; ++i)
        flood["events"].push_back({{"phase", .4}, {"name", "fx"}});
    const AnimationPlayer3D burst(c, a.model, flood);
    rejects([&] { burst.step(a, {.speed = 3, .seconds = 3 * seek.duration}); }, "event budget");
    check(a.animation == "run" && a.blendAnimation == "glide" && near(a.time, .8 * .61),
          "rejected steps leave the sampled pose intact");

    const std::string lua = R"lua(return {update=function(c)
        local path="assets/gait.motion.json"
        local shot=c.animation3D("a",path,{phase=0.49,speed=3,distance=0.07})
        local idle=c.animation3D("b",path,{speed=0,phase=0.5})
        local contact=c.animation3D("b","assets/stance.motion.json",{speed=4,phase=0.5,distance=0})
        assert(shot.stance==nil and math.abs(contact.stance[2]-(0.5+0.12/0.57*0.5))<0.00001)
        c.syncLayers3D("b",1,path,{phase=shot.phase,speed=3.5,root="Arm1",exclude={},modelSpaceRotation=true})
        local layer=c.layer3D("b",2)
        assert(layer.animation=="glide" and layer.weight==0.75 and layer.root=="Arm1")
        assert(c.layer3D("b",1).speed==0)
        assert(math.abs(shot.stride-3.49)<0.00001 and idle.stride==0)
        c.state.phase=shot.phase
        c.state.count=#shot.events
        assert(#idle.events==0 and shot.weight==0.5)
        if not c.frozen then
            assert(shot.events[1].name=="step" and shot.events[1].tag=="R")
            assert(shot.events[1].fraction>0 and shot.events[1].fraction<1)
        end
    end})lua";
    constexpr auto file = "assets/scripts/gait.lua";
    writeBytes(root / file, Bytes(lua.begin(), lua.end()));
    Assets assets({root});
    Json slots = {{"asset", {{"version", "2.0"}}}, {"nodes", Json::array()}, {"skins", Json::array()}};
    slots["skins"].push_back({{"joints", Json::array()}});
    for (int i = 0; i <= 256; ++i) {
        slots["nodes"].push_back({{"translation", {i, 0, 0}}});
        slots["skins"][0]["joints"].push_back(i);
        if (i == 255)
            writeJsonFile(root / "assets/full.gltf", slots);
    }
    writeJsonFile(root / "assets/overflow.gltf", slots);
    const auto full = animation::Rig::load(assets, "assets/full.gltf");
    check(full.bindPose.palettes.front().size() == 256 && full.bindPose.palettes.front()[255][3].x == 255,
          "a full native palette preserves the last matrix");
    rejects([&] { animation::Rig::load(assets, "assets/overflow.gltf"); }, "reject 257 joints without a GPU");
    Script script(assets, file);
    script.call("update", c);
    check(c.state.at("count") == 1 && c.state.at("phase") > .5, "Lua steps one shared profile for two actors");
    c.frozen = true;
    script.call("update", c);
    check(c.state.at("count") == 0 && c.state.at("phase") == .49, "frozen script seeks without advancing");
}
