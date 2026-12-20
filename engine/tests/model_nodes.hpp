#pragma once

void posePoolTests(const animation::Rig& rig, const Mesh& mesh) {
    render::PosePool pool;
    std::vector<Mesh> crowd(80, mesh);
    const auto& first = pool.get(rig, crowd[0], false);
    crowd[1].color.x = .35f;
    check(&pool.get(rig, crowd[1], false) == &first, "tint does not change the pose");
    check(&pool.get(rig, crowd[1], true) != &first, "independent bindings for a fading LOD");
    crowd[2].time = std::nextafter(mesh.time, 1.f);
    check(&pool.get(rig, crowd[2], false) != &first, "adjacent representable phases stay distinct");
    crowd[3].layers.emplace_back().animation = "Punch_Jab";
    check(&pool.get(rig, crowd[3], false) != &first, "an upper-body overlay needs its own pose");
    for (size_t i = 4; i < crowd.size(); ++i) {
        crowd[i].time = float(i) / 60.f;
        pool.get(rig, crowd[i], false);
    }
    check(&pool.get(rig, crowd[0], false) == &first && first.palettes == rig.evaluate(mesh).palettes,
          "hash growth preserves palette references and all exact matches");
    pool.clear();
    crowd[0].time = .4f;
    check(pool.get(rig, crowd[0], false).palettes == rig.evaluate(crowd[0]).palettes,
          "no borrowing across simulation frames");
    pool.clear();
    check(pool.get(rig, mesh, true).palettes == rig.evaluate(mesh, true).palettes,
          "a shrinking crowd retains correct LOD transforms");
}

void socketPoseTests(Context& c, Assets& assets) {
    auto& mesh = *c.world.get("a").mesh;
    const auto original = mesh;
    const auto rig = animation::Rig::load(assets, mesh.model);
    posePoolTests(rig, mesh);
    animation::PoseWorkspace work;
    animation::Pose pose;
    const auto hand = rig.resolve("hand_r", mesh.model);
    const auto foot = rig.resolve("ball_l", mesh.model);
    mesh.blendAnimation = "Walk";
    mesh.blendTime = .47f;
    mesh.blendWeight = .33f;
    for (int pass = 0; pass < 5; ++pass) {
        mesh.time = .12f * pass;
        if (pass == 1) {
            auto& layer = mesh.layers.emplace_back();
            layer.root = "spine_01";
            layer.animation = "Punch_Jab";
            layer.weight = .62f;
            layer.time = .19f;
            layer.modelSpaceRotation = true;
        } else if (pass == 2) {
            auto& layer = mesh.layers.front();
            layer.modelSpaceRotation = false;
            layer.additive = true;
            layer.reference = "Idle_Loop";
        } else if (pass == 3) {
            auto& aim = mesh.constraints.emplace_back();
            aim.node = "spine_03";
            aim.target = {.2f, 1.5f, 1.f};
        } else if (pass == 4) {
            mesh.layers.clear();
            mesh.constraints.clear();
        }
        const auto full = rig.evaluate(mesh);
        work.base.nodes.resize(rig.nodes.size());
        work.base.nodes[foot].translation.x = 124.f;
        rig.evaluate(mesh, false, pose, work, animation::PoseOutput::Sockets);
        rig.resolveJoint(pose, work, hand);
        const bool subset = pass == 0 || pass == 4;
        check(!work.cursors.empty() == subset && (!subset || work.base.nodes[foot].translation.x == 124.f),
              "querying a hand skips unrelated local curves only on an unmodified linear player");
        check(pose.palettes.empty() && !full.palettes.empty(), "sockets never build GPU skinning matrices");
        check(pass == 3 ? work.resolved.empty() : work.resolved[hand] && !work.resolved[foot],
              "defer unrelated branches unless constraints need the whole pose");
        for (size_t i = 0; i < rig.nodes.size(); ++i) {
            rig.resolveJoint(pose, work, i);
            check(pose.matrices[i] == full.matrices[i] && c.socket("a", "#" + std::to_string(i)) == full.matrices[i],
                  "socket, lazy FK and skinning agree at each joint");
        }
        rig.evaluate(mesh, false, pose, work, animation::PoseOutput::Skin);
        check(work.cursors.empty() && pose.matrices == full.matrices && pose.palettes == full.palettes,
              "reusable skinning output does not retain deferred socket cursors");
    }
    const auto prior = c.socket("a", "hand_r");
    const auto saved = mesh;
    mesh.time = .9f;
    mesh.constraints.emplace_back().node = "missing";
    rejects([&] { c.socket("a", "hand_r"); }, "failed attachment update");
    mesh = saved;
    check(c.socket("a", "hand_r") == prior, "failed sample cannot poison previously valid cache key");
    mesh = original;
}

void modelNodesTests() {
    animation::NodeLayout layout;
    layout.parents = {4, 4, -2, -1, 3};
    layout.sceneOrder = {3, 4, 0, 1};
    layout.nodeNames = {{"sword", 0}, {"shield", 1}, {"inactive", 2}, {"hero", 3}, {"slot", 4}};
    std::vector<uint8_t> mask;
    NodeRules3D chosen{{"slot", false}, {"sword", true}};
    layout.select(chosen, mask, "test");
    check(mask[0] && !mask[1] && mask[3] && !mask[4], "nearest glTF subtree with reversed node indices");
    layout.select({{"*", false}, {"slot", true}, {"#0", false}}, mask, "test");
    check(!mask[0] && mask[1] && !mask[3] && mask[4], "global default and indexed overrides");
    layout.select({}, mask, "test");
    check(mask.empty(), "unfiltered submissions reuse storage and clear the prior mask");
    rejects([&] { layout.select({{"#0", true}, {"sword", false}}, mask, "test"); }, "conflicting aliases");
    rejects([&] { layout.resolve("inactive", "test"); }, "inactive glTF node");
    rejects([&] { layout.resolve("#200", "test"); }, "out-of-range glTF index");
    layout.ambiguous[0] = {1};
    rejects([&] { layout.resolve("sword", "test"); }, "ambiguous glTF name");
    check(layout.resolve("#0", "test") == 0, "index disambiguates a repeated name");
    rejects([&] { NodeRules3D{{"slot", true}, {"slot", false}}; }, "duplicate C++ rules");
    rejects([&] { NodeRules3D{{"", true}}; }, "empty C++ selector");

    auto data = Json::parse(R"({"name":"nodes","entities":[
        {"id":"actor","mesh":{"model":"assets/model.glb","nodes":{"*":false,"Body":true}},
         "body3d":{"shape":"mesh","nodes":{"Collision":true}}}]})");
    const auto world = World::fromJson(data);
    const auto saved = World::fromJson(world.toJson());
    const auto& actor = saved.get("actor");
    check(!actor.mesh->nodes.values().at("*") && actor.mesh->nodes.values().at("Body") &&
              actor.body3d->nodes.values().at("Collision"),
          "render and static physics rules survive scene serialization");
    auto& mesh = data["entities"][0]["mesh"];
    mesh["nodes"] = {{"slot", "false"}};
    rejects([&] { World::fromJson(data); }, "non-boolean node rule");
    mesh["nodes"] = {{"#0", false}};
    mesh["lodModel"] = "assets/other.glb";
    mesh["lodDistance"] = 5;
    rejects([&] { World::fromJson(data); }, "unsafe cross-file node index");
    mesh["nodes"] = {{"Body", true}};
    mesh["lodModel"] = "@cube";
    rejects([&] { World::fromJson(data); }, "primitive LOD cannot resolve glTF names");

    const auto root = pathFromUtf8(TEST_OUTPUT) / "nodes";
    const auto sample = pathFromUtf8(TEST_FIXTURES).parent_path().parent_path() / "templates/locomotion/assets";
    writeBytes(root / "assets/actor.glb", readBytes(sample / "models/actor.glb"));
    writeJsonFile(root / "game.json",
                  Json::parse(R"({"id":"nodes","width":320,"height":180,"scene":"scenes/main.json"})"));
    writeJsonFile(root / "scenes/main.json", Json::parse(R"({"name":"nodes","entities":[
        {"id":"a","mesh":{"model":"assets/actor.glb","nodes":{"Mannequin":false},"animation":"Jog","time":0.1}},
        {"id":"b","mesh":{"model":"assets/actor.glb"}}]})"));
    Runtime app({root}, {}, true);
    app.start();
    auto& c = app.context();
    const auto before = c.socket("a", "hand_l");
    check(!c.nodeVisible3D("a", "Mannequin") && c.nodeVisible3D("b", "Mannequin"), "independent instance rules");
    c.nodes3D("a", {{"*", false}, {"Mannequin", true}});
    check(!c.nodeVisible3D("a", "hand_l") && c.nodeVisible3D("a", "Mannequin"), "skinned node independent of skeleton");
    check(before == c.socket("a", "hand_l") && before == c.socket("a", "#22"), "hidden branches keep exact sockets");
    c.world.get("a").mesh->time = .33f;
    check(before != c.socket("a", "hand_l"), "hidden sockets follow animation");
    rejects([&] { c.nodes3D("a", {{"misspelled", false}}); }, "reject invalid replacement");
    check(!c.nodeVisible3D("a", "hand_l"), "failed replacement is atomic");
    const auto path = "assets/scripts/nodes.lua";
    const std::string source = R"lua(return {
        update=function(c)
            local rules=c.nodes3D("a")
            assert(rules["*"]==false and rules.Mannequin)
            c.nodes3D("a",{root=false, hand_l=true})
            assert(c.nodeVisible3D("a","hand_l") and not c.nodeVisible3D("a","hand_r"))
            assert(c.entity("a").nodes.root==false)
            c.nodes3D("a",{})
            assert(c.nodeVisible3D("a","hand_r"))
        end,
        draw=function(c)
            assert(c.nodeVisible3D("b","hand_l") and not next(c.nodes3D("b")))
            c.nodes3D("a",{root=false})
        end
    })lua";
    writeBytes(root / path, Bytes(source.begin(), source.end()));
    Assets assets({root});
    socketPoseTests(c, assets);
    Script script(assets, path);
    script.call("update", c);
    rejects([&] { script.call("draw", c); }, "node rule writes rejected during draw");
    check(c.world.get("a").mesh->nodes.empty(), "cleared node overrides survive read-only draw");
}
