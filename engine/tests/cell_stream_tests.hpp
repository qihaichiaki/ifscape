#pragma once

void cellStreamTests() {
    auto root = pathFromUtf8(TEST_OUTPUT) / "additive";
    writeJsonFile(root / "game.json",
                  Json::parse(R"({"id":"stream","width":320,"height":180,"scene":"scenes/root.json"})"));
    auto scene = Json::parse(R"({"name":"stream","entities":[{"id":"player"},{"id":"bag","parent":"player"}],
        "partition":{"follow":"bag","loadDistance":2,"keepDistance":4,"prepareDistance":35,"cells":[
            {"id":"alpha","scene":"scenes/house.json","size":[8,4,8]},
            {"id":"beta","scene":"scenes/house.json","origin":[30,0,0],"center":[1,0,0]},
            {"id":"bad","scene":"scenes/root.json","origin":[22,0,0]},
            {"id":"badmesh","scene":"scenes/missing.json","origin":[55,0,0]},
            {"id":"overflow","scene":"scenes/zones.json","origin":[60,0,0]}
        ]}})");
    writeJsonFile(root / "scenes/root.json", scene);
    writeJsonFile(root / "scenes/house.json", Json::parse(R"({"name":"house","entities":[
        {"id":"floor","body3d":{"size":[2,1,2]}},
        {"id":"music","parent":"floor","position":[2,3,4],"acousticZone":{"size":[4,5,6]}}]})"));
    writeJsonFile(root / "scenes/missing.json", Json::parse(R"({"name":"badmesh","entities":[
        {"id":"floor","body3d":{"shape":"mesh","model":"assets/no_such_model.glb"}}]})"));
    auto zones = Json::array();
    for (size_t i = 0; i < World::maxAcousticZones; ++i)
        zones.push_back({{"id", "zone." + std::to_string(i)}, {"acousticZone", Json::object()}});
    writeJsonFile(root / "scenes/zones.json", {{"name", "zones"}, {"entities", zones}});
    Runtime app({root}, {}, true);
    app.start();
    auto& c = app.context();
    auto& w = c.world;
    auto* player = &w.get("player");
    auto* floor = &w.get("alpha/floor");
    auto first = floor->instance;
    const auto active = c.cells3D();
    check(active["active"] == Json::array({"alpha"}), "initial additive scene before script start");
    rejects([&] { c.stream3D({Vec3(22, 0, 0)}); }, "reject nested link");
    rejects([&] { c.stream3D({Vec3(55, 0, 0)}); }, "reject unavailable mesh before unloading current cells");
    rejects([&] { c.stream3D({}, {"overflow"}); }, "reject acoustic budget overflow across cells");
    rejects([&] { c.stream3D({}, {"missing"}); }, "reject unknown pin");
    rejects([&] { c.stream3D({Vec3(std::numeric_limits<float>::quiet_NaN())}); }, "reject invalid source");
    check(c.cells3D() == active && &w.get("alpha/floor") == floor && w.acousticZones().size() == 1,
          "failed activation leaves old world intact");
    w.create("independent").parent = "alpha/floor";
    rejects([&] { c.stream3D({Vec3(31, 0, 0)}); }, "persistent children may not dangle");
    w.get("independent").parent.clear();
    w.create("alpha/transient");
    c.stream3D({Vec3(31, 0, 0)});
    check(w.find("alpha/transient") == nullptr && !w.find("alpha/floor") && &w.get("player") == player,
          "leave namespace without moving persistent nodes");
    check(w.worldPoint("beta/music", Vec3(0)) == Vec3(32, 3, 4) && w.acousticZones().contains("beta/music"),
          "instance translation and ownership");
    auto hit = c.raycast({30, 4, 0}, {0, -1, 0}, 10);
    check(hit && hit->id == "beta/floor", "explicit transfer updates collision queries immediately");
    c.stream3D();
    check(w.get("alpha/floor").instance != first, "restored instance receives fresh identity");
    w.get("player").position.x = 8;
    app.tick();
    check(w.find("alpha/floor") && c.cells3D()["entered"].empty(), "retain at exact outer threshold");
    w.get("player").position.x = 8.01f;
    app.tick();
    check(w.find("alpha/floor") == nullptr && c.cells3D()["left"] == Json::array({"alpha"}),
          "unload outside hysteresis");
    w.get("player").position.x = 6;
    app.tick();
    check(w.find("alpha/floor") && c.cells3D()["entered"] == Json::array({"alpha"}), "enter at exact inner threshold");
    app.reset();
    check(app.context().cells3D() == active, "reset restores default source and cell state");
    app.stop();
    for (auto key : {"loadDistance", "keepDistance", "prepareDistance"}) {
        auto invalid = scene["partition"];
        invalid[key] = -1;
        rejects([&] { ifscape::scene::CellIndex index(invalid); }, "reject negative distances");
    }
    for (auto badPath : {"assets/bad.json", "scenes/../private.json", "scenes/bad\\house.json", "scenes//bad.json"}) {
        auto invalid = scene["partition"];
        invalid["cells"][0]["scene"] = badPath;
        rejects([&] { ifscape::scene::CellIndex index(invalid); }, "reject non-canonical paths before reading");
    }
    scene["partition"]["cells"][1]["id"] = "alpha";
    rejects([&] { ifscape::scene::CellIndex index(scene.at("partition")); }, "reject duplicate id");
}
