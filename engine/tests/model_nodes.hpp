#pragma once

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
    layout.ambiguous.insert(0);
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
    Script script(assets, path);
    script.call("update", c);
    rejects([&] { script.call("draw", c); }, "node rule writes rejected during draw");
    check(c.world.get("a").mesh->nodes.empty(), "cleared node overrides survive read-only draw");
}
