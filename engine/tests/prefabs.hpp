void prefabTests() {
    const auto scene = Json::parse(R"({
        "name":"pier","prefabs":{
            "tower":{"source":"assets/tower.prefab.json"},
            "beacon":{"source":"assets/tower.prefab.json","children":{"lamp":{"light":{"intensity":19}}}}
        },"entities":[
            {"id":"east","prefab":"beacon","position":[2,0,1],"children":{"lamp":{"children":{"cap":null}}}},
            {"id":"west","prefab":"tower"}
        ]
    })");
    const auto tower = Json::parse(R"({
        "body3d":{"size":[1,2,1]},"children":{
            "lamp":{"source":"assets/lamp.prefab.json","position":[0,2,0]},
            "sign":{"sprite":{"size":[2,1]}}
        }
    })");
    const auto lamp = Json::parse(R"({
        "light":{"intensity":11,"range":5},
        "children":{"cap":{"position":[0,0.5,0],"mesh":{"model":"@cube"}}}
    })");
    int reads = 0;
    auto world = World::fromJson(scene, [&](const std::string& path) {
        ++reads;
        return path == "assets/lamp.prefab.json" ? lamp : tower;
    });
    check(reads == 2 && world.entities().size() == 7 && !world.find("east/lamp/cap"), "cached multi-file prefab");
    check(world.get("east/lamp").light->intensity == 19 && world.get("west/lamp").light->intensity == 11,
          "isolated nested prefab changes");
    check(world.worldPoint("east/lamp", Vec3(0)) == Vec3(2, 2, 1) &&
              world.worldPoint("west/lamp/cap", Vec3(0)) == Vec3(0, 2.5f, 0),
          "symbolic child ids and transforms");
    const auto baked = world.toJson();
    check(World::fromJson(baked).toJson() == baked, "self-contained compiled prefab roundtrip");
    auto& root = world.create("north", "beacon", Json::parse(R"({"children":{"sign":null}})"));
    check(reads == 2 && root.body3d && world.get("north/lamp").light->intensity == 19 && !world.find("north/sign"),
          "spawning does not re-read disk");
    rejects([&] { world.create("bad", "beacon", Json::parse(R"({"children":{"lamp":{"light":{"range":-1}}}})")); },
            "invalid descendants reject the whole instance");
    rejects([&] { world.create("bad", "beacon", Json::parse(R"({"children":{"oops":{}}})")); }, "typos in overrides");
    rejects([&] { world.create("bad", "beacon", Json::parse(R"({"children":{"lamp":{"parent":""}}})")); },
            "cannot detach descendants");
    check(!world.find("bad") && !world.find("bad/lamp"), "no partial creations");
    const auto next = world.create("collision/sign").instance;
    rejects([&] { world.create("collision", "tower"); }, "pre-existing child name");
    check(world.get("collision/sign").instance == next && !world.find("collision") && !world.find("collision/lamp") &&
              world.create("sentinel").instance == next + 1,
          "spawn rollback preserves old keys and monotonic instance ids");
    world.destroy("north");
    check(!world.find("north/lamp/cap") && world.find("west/lamp/cap"), "recursive prefab removal");
    rejects([&] { World::fromJson(scene); }, "external prefab needs a loader");
    rejects([&] { World::fromJson(scene, [&](auto&) { return tower; }); }, "cyclic prefab source");
    auto bad = scene;
    bad["prefabs"]["tower"]["source"] = "assets/../outside.prefab.json";
    rejects([&] { World::fromJson(bad, [&](auto&) { return lamp; }); }, "prefab traversal");
    bad = scene;
    bad["prefabs"]["tower"]["children"]["lamp"]["body3d"] = {{"type", "static"}};
    rejects([&] { World::fromJson(bad, [&](auto&) { return lamp; }); }, "no child physics");
}
