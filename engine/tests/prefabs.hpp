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
    const auto shared = Json::parse(R"({
        "name":"shop",
        "prefabs":{"stand":{"children":{"disc":{"mesh":{"model":"@sphere","materials":{
            "*":{"source":"assets/brass.material.json","roughness":0.32}
        }}}}}},
        "entities":[
            {"id":"one","prefab":"stand"},
            {"id":"two","prefab":"stand","children":{"disc":{"mesh":{"materials":{
                "*":{"source":"assets/red.material.json","roughness":null}
            }}}}},
            {"id":"three","mesh":{"model":"@cube","materials":{
                "*":{"source":"assets/brass.material.json","anisotropy":0.75}
            }}}
        ]})");
    reads = 0;
    auto shop = World::fromJson(shared, [&](const std::string& name) -> Json {
        ++reads;
        if (name == "assets/brass.material.json")
            return {{"metallic", 1}, {"roughness", .62}, {"albedo", "assets/grain.png"}};
        return {{"clearcoat", .95}, {"roughness", .5}, {"ior", 1.4}};
    });
    auto surface = [&](const std::string& id) -> Material3D& { return shop.get(id).mesh->materials.at("*"); };
    check(reads == 2 && surface("one/disc").roughness == .32f && surface("three").roughness == .62f &&
              surface("three").anisotropy == .75f && surface("one/disc").metallic == 1,
          "resolve material sources once per document");
    check(surface("two/disc").metallic == -1 && surface("two/disc").albedo.empty() &&
              surface("two/disc").roughness == .5f && surface("two/disc").clearcoat == .95f,
          "replacement source and removed local override see only the new material");
    surface("one/disc").metallic = 0;
    shop.create("copy", "stand");
    check(surface("copy/disc").metallic == 1 && surface("three").metallic == 1 && reads == 2,
          "immutable source, independent instances, spawning after unmount");
    const auto saved = shop.toJson();
    ifscape::scene::MaterialLibrary paint([](auto&) -> Json { return {{"emission", {3, 2, 1}}, {"anisotropy", .4}}; });
    auto& active = surface("three");
    const auto original = active;
    rejects(
        [&] {
            paint.apply(active, {{"source", "assets/red.material.json"}, {"clearcoatNormal", "assets/../bad.png"}});
        },
        "invalid local texture aborts a source change");
    check(active == original, "failed source change leaves all appearance and provenance intact");
    paint.apply(active, {{"source", "assets/red.material.json"}, {"roughness", .32}});
    check(active.albedo.empty() && active.emission == Vec3(3, 2, 1) && active.roughness == .32f &&
              active.sourceFile == "assets/red.material.json",
          "runtime material replacement discards earlier slot fields");
    check(World::fromJson(saved).toJson() == saved, "compiled material sources round trip with no loader");
    rejects([&] { World::fromJson(shared); }, "reject unresolved material source");
    rejects([&] { World::fromJson(shared, [](auto&) -> Json { return {{"source", "assets/red.material.json"}}; }); },
            "no implicit links between material files");
    rejects([&] { World::fromJson(shared, [](auto&) -> Json { return {{"roughness", 12}}; }); },
            "validate base even when the instance would hide it");
    auto outside = shared;
    outside["entities"][2]["mesh"]["materials"]["*"]["source"] = "assets/../outside.material.json";
    rejects([&] { World::fromJson(outside, [](auto&) { return Json::object(); }); },
            "reject noncanonical material paths");
}
