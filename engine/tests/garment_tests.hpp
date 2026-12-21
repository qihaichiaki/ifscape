// No character files. The same two strands exercise point, skinned,
// moving obstacle and panel contacts in the native and chain paths.
void garmentTests() {
    using namespace animation;
    auto rig = ribbonRig();
    Mesh mesh;
    mesh.model = "assets/ribbon.glb";
    const auto compile = [&](const Json& profile) {
        return std::make_shared<const SpringProfile>(rig, mesh.model, profile);
    };
    const Mat4 identity(1);
    SpringTick3D tick;
    auto buffered = Json::parse(R"({
        "schema":"ifscape.spring/1","substeps":1,"iterations":1,
        "groups":[{"chains":[["l","l-mid"]],"frequency":1,"gravity":0,"drag":10,"limit":60}]
    })");
    const auto gustAngle = [&](float wind) {
        SpringTick3D gust;
        gust.wind.z = wind;
        advanceSprings(rig, mesh, identity, compile(buffered), gust);
        const auto d = Vec3(rig.evaluate(mesh).matrices[1][3]) - rig.nodes[2].translation;
        return glm::degrees(std::atan2(d.z, -d.y));
    };
    const auto breeze = gustAngle(4);
    const auto strong = gustAngle(32);
    auto& stop = buffered["groups"][0]["softLimit"];
    stop = {{"angle",8},{"frequency",16},{"damping",.7}};
    const auto yielded = gustAngle(32);
    check(breeze > 1 && std::abs(gustAngle(4) - breeze) < 1.e-5f && yielded > 8 && yielded < strong - 5,
          "spring3D angular stop preserves the free cone and absorbs overtravel elastically");
    buffered["iterations"] = 8;
    check(std::abs(gustAngle(32) - yielded) < .001f,
          "spring3D an angular stop acts once per substep regardless of collision iterations");
    for (auto bad : {R"({})",R"({"angle":60})",R"({"angle":5,"damping":-1})",R"({"angle":5,"frequency":0})"}) {
        stop = Json::parse(bad);
        rejects([&] { compile(buffered); }, "spring3D rejects invalid soft angular limits");
    }
    auto chain = Json::parse(R"({
        "schema":"ifscape.spring/1", "substeps":1,
        "groups":[{"chains":[["l","l-mid","l-tip"]],"limit":90,"gravity":0,
                   "edgeContact":true,"collide":["zip"]}],
        "colliders":{"zip":{"nodeA":"body","a":[-0.04,-0.226,0],"radius":0.006,"continuous":true}}
    })");
    // The contact is not on a tip or midpoint, and falls between ticks.
    // Use slot 63 so an accidentally truncated grid mask misses it.
    for (int i = 0; i < 63; ++i)
        chain["colliders"]["far" + std::to_string(i)] = {{"nodeA","body"},{"radius",.1},{"a",{2,0,0}}};
    auto sweep = compile(chain);
    rig.nodes[6].translation.z = -.03f;
    advanceSprings(rig, mesh, identity, sweep, tick);
    rig.nodes[6].translation.z = .03f;
    auto report = advanceSprings(rig, mesh, identity, sweep, tick);
    check(report.sweepContacts && rig.evaluate(mesh).matrices[1][3].z > .01f,
          "spring3D moving capsule strikes a link a quarter of the way along it, collider 63");
    rig.nodes[6].translation.z = 0;
    chain["colliders"]["zip"]["continuous"] = false;
    chain["groups"][0]["prediction"] = .02;
    rejects([&] { compile(chain); }, "spring3D prediction requires a swept contact");

    auto skin = Json::parse(R"({
        "schema":"ifscape.spring/1","substeps":1,
        "groups":[{"chains":[["l","l-mid","l-tip"],["r","r-mid","r-tip"]],"gravity":0}],
        "colliders":{"pin":{"nodeA":"body","a":[0,-0.27,-0.004],"radius":0.017,"contactHalfLife":0.01}},
        "skinContacts":[{"samples":[[
           {"node":"l-mid","offset":[0.04,-0.09,0],"weight":0.75},
           {"node":"r-mid","offset":[-0.04,-0.09,0],"weight":0.25}]],
           "collide":["pin"],"radius":0.001,"compliance":0.04}]
    })");
    report = advanceSprings(rig, mesh, identity, compile(skin), tick);
    const auto posed = rig.evaluate(mesh);
    const auto lz = (posed.matrices[1] * Vec4(.04f, -.09f, 0, 1)).z;
    const auto rz = (posed.matrices[4] * Vec4(-.04f, -.09f, 0, 1)).z;
    check(report.skinContacts == 1 && lz > 2.5f * rz && rz > .001f,
          "spring3D a virtual particle distributes a capsule response by its two skin weights");
    // A pin touches the base of a sideways attachment, with no leverage
    // on its own tip. The load must travel through the supporting guides.
    auto branch = Json::parse(R"({
        "schema":"ifscape.spring/1","substeps":1,"iterations":4,
        "groups":[{"gravity":0,"chains":[{"nodes":["l"],"tip":[0,-0.18,0]},
                                         {"nodes":["l-tip"],"tip":[0.07,0,0]}]}],
        "colliders":{"pin":{"nodeA":"body","a":[-0.04,-0.36,-0.008],"radius":0.018}},
        "skinContacts":[{"samples":[[{"node":"l-tip","offset":[0,0,0]}]],
                         "collide":["pin"],"compliance":0}]
    })");
    advanceSprings(rig, mesh, identity, compile(branch), tick);
    const auto carried = rig.evaluate(mesh);
    check(std::abs(carried.matrices[0][3].z - .01f) < .0001f &&
              std::abs(carried.matrices[1][3].z - .005f) < .0001f,
          "spring3D off-axis attachment contact moves its support through an unkeyed helper");
    branch["groups"][0]["chains"].push_back(Json::parse(R"({"nodes":["l-mid"],"tip":[0,-0.09,0]})"));
    advanceSprings(rig, mesh, identity, compile(branch), tick);
    const auto nested = rig.evaluate(mesh);
    check(std::abs(nested.matrices[0][3].z - .01f) < .0001f && nested.matrices[1][3].z < -.0015f,
          "spring3D nested attachment transmits the opposite reaction behind the fulcrum");
    auto patchLoad = skin;
    auto& area = patchLoad["skinContacts"][0];
    area["patch"] = true;
    const auto witness = area["samples"][0];
    for (int i = 0; i < 6; ++i)
        area["samples"].push_back(witness);
    report = advanceSprings(rig, mesh, identity, compile(patchLoad), tick);
    const auto once = rig.evaluate(mesh);
    check(report.skinContacts == 7 &&
              std::abs((once.matrices[1] * Vec4(.04f, -.09f, 0, 1)).z - lz) < 1.e-6f &&
              std::abs((once.matrices[4] * Vec4(-.04f, -.09f, 0, 1)).z - rz) < 1.e-6f,
          "spring3D duplicate patch witnesses preserve total load and skin distribution");
    auto layered = patchLoad;
    auto& contacts = layered["skinContacts"];
    contacts.push_back(Json::parse(R"({"a":[{"node":"body","offset":[0,-0.27,0.001]}],
        "b":[{"node":"l-mid","offset":[0.04,-0.09,0]}],"fraction":0.9,"compliance":0})"));
    const auto underLoad = [&] {
        advanceSprings(rig, mesh, identity, compile(layered), tick);
        return (rig.evaluate(mesh).matrices[1] * Vec4(.04f, -.09f, 0, 1)).z;
    };
    const auto gap = underLoad();
    std::swap(contacts[0], contacts[1]);
    check(gap < .0002f && std::abs(gap - underLoad()) < 1.e-6f,
          "spring3D restores layer order after capsule pressure in either declaration order");
    for (auto patch : {R"({"collide":[]})", R"({"collide":["bad"]})", R"({"collide":["pin","pin"]})",
                       R"({"samples":[[{"node":"body","offset":[0,0,0]}]]})", R"({"samples":[[]]})",
                       R"({"samples":[[{"node":"l","weight":0.5,"offset":[0,0,0]}]]})"}) {
        auto invalid = skin;
        invalid["skinContacts"][0].update(Json::parse(patch));
        rejects([&] { compile(invalid); }, "spring3D invalid virtual particle");
    }

    auto reactive = Json::parse(R"({
        "schema":"ifscape.spring/1",
        "groups":[{"chains":[["l","l-mid","l-tip"],["r","r-mid","r-tip"]],"gravity":0,
                   "fabric":{"collide":["cuff"]}}],
        "colliders":{"cuff":{"nodeA":"body","a":[0.05,-0.18,0],"radius":0.03,
                             "inside":"l","insideOffset":[0,-0.18,0],"wrap":0.02}},
        "reactions":[{"node":"body","axis":[0,0,1],"colliders":["cuff"],"limit":8,"share":0.6}]
    })");
    const auto response = compile(reactive);
    for (int i = 0; i < 15; ++i)
        report = advanceSprings(rig, mesh, identity, response, tick);
    check(report.maxDeflection > 1 && report.maxDeflection < 8 &&
              rig.evaluate(mesh).matrices[6][0].y > .01f,
          "spring3D one-sided reaction yields to the fabric without feeding back its own offset");
    rig.nodes[6].translation.x = .5f;
    for (int i = 0; i < 45; ++i)
        report = advanceSprings(rig, mesh, identity, response, tick);
    check(report.maxDeflection < .01f, "spring3D contact hinge releases");
    rig.nodes[6].translation.x = 0;
    auto against = reactive;
    against["groups"][0].erase("fabric");
    auto& objects = against["reactions"][0]["colliders"];
    objects = Json::parse(R"([{"name":"cuff","against":[{"node":"r","offset":[0,-0.18,0]}]}])");
    report = advanceSprings(rig, mesh, identity, compile(against), tick);
    const auto angle = report.maxDeflection;
    auto& sample = objects[0]["against"][0];
    sample["resistance"] = .25;
    report = advanceSprings(rig, mesh, identity, compile(against), tick);
    check(angle > 1 && angle < 8 && std::abs(report.maxDeflection - angle * .25f) < .001f,
          "spring3D an independent probe can yield to a slow brush without a cloth panel");
    sample["node"] = "body";
    rejects([&] { compile(against); }, "spring3D rejects a reaction probe carried by itself");
    sample["node"] = "r";
    sample["resistance"] = 2;
    rejects([&] { compile(against); }, "spring3D reaction probe resistance is a fraction");
    objects[0]["against"] = Json::array();
    rejects([&] { compile(against); }, "spring3D empty reaction probe list");
    for (auto patch : {R"({"node":"l"})", R"({"axis":[0,0,0]})", R"({"colliders":[]})"}) {
        auto invalid = reactive;
        invalid["reactions"][0].update(Json::parse(patch));
        rejects([&] { compile(invalid); }, "spring3D invalid reaction");
    }

#ifdef _WIN32
    auto soft = Json::parse(R"({
        "schema":"ifscape.spring/1",
        "groups":[{"chains":[["l","l-mid","l-tip"],["r","r-mid","r-tip"]],"gravity":0,
                   "collide":["rail"],"fabric":{"pressure":1.5,"material":{"twist":6}}}],
        "colliders":{"rail":{"nodeA":"body","a":[-0.05,-0.18,0],"radius":0.017}},
        "softBody":{"frame":"#6","maxTravel":0.5,"substeps":2,"iterations":4,
                    "strain":0.15,"biasStrain":0.2}
    })");
    // Use a separate animated frame so the obstacle can move relative to it.
    rig.nodes.emplace_back();
    rig.parents.push_back(-1);
    rig.nodes.back().parent = -1;
    rig.hierarchy.build(rig.nodes);
    soft["softBody"]["frame"] = "#7";
    auto fabric = compile(soft);
    tick = {};
    report = advanceSprings(rig, mesh, identity, fabric, tick);
    check(report.reset && report.softVertices == 6 && report.softSubsteps == 2 &&
              report.softContacts > 0 && report.maxOffset > .005f,
          "Jolt cooks pins and dynamic rows and returns the final contact manifold");
    auto frozen = mesh;
    {
        // The first pose can be well outside the bind bounds, even
        // though the rail and the free vertices still coincide.
        auto shifted = soft;
        shifted["softBody"]["substeps"] = 1;
        const auto live = compile(shifted);
        rig.nodes[7].translation.x = .5f;
        Mesh sample;
        sample.model = mesh.model;
        const auto start = advanceSprings(rig, sample, identity, live, SpringTick3D{});
        rig.nodes[7].translation.x = 0;
        check(start.softContacts && start.maxOffset > .005f, "Jolt validates the posed bounds on a hard reset");
    }
    tick.wind = Vec3(0, 0, 3);
    for (int k = 0; k < 8; ++k)
        advanceSprings(rig, mesh, identity, fabric, tick);
    auto checkpoint = mesh;
    tick.wind = Vec3(1, 0, -2);
    report = advanceSprings(rig, mesh, identity, fabric, tick);
    const auto reference = rig.evaluate(mesh).matrices;
    auto clone = frozen;
    SpringTick3D other;
    other.wind = Vec3(-1, 0, 4);
    for (int k = 0; k < 20; ++k)
        advanceSprings(rig, clone, identity, fabric, other);
    advanceSprings(rig, checkpoint, identity, fabric, tick);
    check(rig.evaluate(checkpoint).matrices == reference && rig.evaluate(mesh).matrices == reference &&
              rig.evaluate(clone).matrices != reference,
          "Jolt sheets have actor-local snapshots, independent of evaluation and rewind order");
    other.seconds = 0;
    const auto previous = clone.springs;
    advanceSprings(rig, clone, identity, fabric, other);
    check(clone.springs == previous, "Jolt paused update shares the previous snapshot");
    other.seconds = 1.e-32f;
    advanceSprings(rig, clone, identity, fabric, other);
    check(clone.springs == previous, "Jolt sub-microsecond update preserves rod and contact history");
    rig.nodes[6].translation.x = .12f;
    report = advanceSprings(rig, clone, identity, fabric, tick);
    check(report.softSubsteps == 8, "Jolt redistributes iterations for a fast obstacle");
    rig.nodes[6].translation.x = 0;
    report = advanceSprings(rig, clone, glm::translate(identity, Vec3(6, 0, 0)), fabric, SpringTick3D{});
    check(report.reset && rig.evaluate(clone).matrices == rig.evaluate(frozen).matrices,
          "Jolt teleport restarts contacts and rods from a clean state");
    other.seconds = .1f;
    report = advanceSprings(rig, clone, identity, fabric, other);
    check(report.softSubsteps == 12 && std::isfinite(report.maxOffset), "Jolt long frames retain collision refreshes");
    auto stiff = soft;
    stiff["groups"][0].erase("collide");
    stiff["groups"][0]["frequency"] = 45;
    auto stiffProfile = compile(stiff);
    tick.wind = Vec3(0, 0, 12);
    for (int i = 0; i < 10; ++i)
        report = advanceSprings(rig, mesh, identity, stiffProfile, tick);
    float forced = report.maxOffset;
    tick.wind = Vec3(0);
    for (int i = 0; i < 150; ++i)
        report = advanceSprings(rig, mesh, identity, stiffProfile, tick);
    check(forced > .00001f && report.maxOffset < .00001f,
          "Jolt a stiff animated target settles even above the tick Nyquist frequency");

    // Push the middle of the left warp by 15 mm. With one pass and no
    // gravity, the tip receives just the kernel at arc / spread = 0.2.
    auto pressure = soft;
    pressure["groups"][0].erase("collide");
    pressure["groups"][0]["fabric"]["material"]["contactSpread"] = .9;
    pressure["softBody"]["passes"] = 1;
    pressure["colliders"]["rail"] = {{"nodeA","body"},{"a",{-.04,-.18,-.005}},{"radius",.02}};
    pressure["skinContacts"] = Json::parse(R"([{"samples":[[{"node":"l-mid","offset":[0,0,0]}]],
        "collide":["rail"],"compliance":0}])");
    report = advanceSprings(rig, mesh, identity, compile(pressure), SpringTick3D{});
    auto bent = rig.evaluate(mesh);
    check(report.skinContacts == 1 && std::abs(bent.matrices[1][3].z - .015f) < .0001f &&
              std::abs(bent.matrices[0][3].z - .015f * .73728f) < .0001f &&
              std::abs(bent.matrices[3][3].z) < .0001f && std::abs(bent.matrices[2][3].z) < .0001f,
          "Jolt skinned pressure follows rest arc length, respecting pins and separate columns");
    pressure["groups"][0]["fabric"]["material"]["contactSpread"] = -.1;
    rejects([&] { compile(pressure); }, "Jolt negative contact spread");

    {
        // Jolt may reverse an obtuse rod while transporting its frame.
        // Both columns fold back 120 degrees, with no load at rest.
        auto folded = soft;
        folded["groups"][0].erase("collide");
        for (auto i : {0,3})
            rig.nodes[i].translation = Vec3(0, .09f, .09f * std::sqrt(3.f));
        Mesh sample;
        sample.model = mesh.model;
        const auto unloaded = rig.evaluate(sample).matrices;
        report = advanceSprings(rig, sample, identity, compile(folded), SpringTick3D{});
        const auto settled = rig.evaluate(sample).matrices;
        for (auto i : {0,1,3,4})
            check(glm::distance(settled[i][3], unloaded[i][3]) < .0001f,
                  "Jolt rod directors retain the downstream direction across an obtuse rest fold");
        for (auto i : {0,3})
            rig.nodes[i].translation = Vec3(0, -.18f, 0);
    }
    {
        // Two unconnected horizontal panels with different gravity.
        auto flat = ribbonRig();
        for (int i : {0,1,3,4})
            flat.nodes[i].translation = Vec3(0, 0, .18f);
        for (int i = 0; i < 6; ++i) {
            auto node = flat.nodes[i];
            if (node.parent < 0)
                node.translation.x += .5f;
            else
                node.parent += 7;
            flat.parents.push_back(node.parent);
            flat.nodes.push_back(node);
        }
        flat.hierarchy.build(flat.nodes);
        auto panels = soft;
        panels["softBody"]["frame"] = "body";
        panels["groups"][0].erase("collide");
        auto loaded = panels["groups"][0];
        loaded["gravity"] = 1;
        loaded["chains"] = Json::parse(R"([["#9","#8","#7"],["#12","#11","#10"]])");
        panels["groups"].push_back(loaded);
        const auto sample = [&] {
            Mesh pair;
            pair.model = mesh.model;
            auto s = std::make_shared<const SpringProfile>(flat, pair.model, panels);
            advanceSprings(flat, pair, identity, s, SpringTick3D{});
            const auto m = flat.evaluate(pair).matrices;
            return Vec2(m[0][3].y, m[7][3].y);
        };
        const auto first = sample();
        std::swap(panels["groups"][0], panels["groups"][1]);
        const auto second = sample();
        check(std::abs(first.x) < 1.e-5f && first.y < -.0001f && glm::distance(first, second) < 1.e-5f,
              "Jolt sheet gravity is independent of declaration order");
    }

    // Moving the cylinder along its own long axis leaves its contact
    // geometry unchanged. Only relative surface friction can drag the hem.
    auto rail = soft;
    rail["groups"][0]["fabric"] = Json::object();
    rail["colliders"]["rail"] = {{"nodeA","body"},{"a",{-1,-.36,-.01}},{"b",{1,-.36,-.01}},
                                  {"radius",.025},{"friction",1}};
    rail["softBody"]["friction"] = 1;
    auto dragProfile = compile(rail);
    auto slide = [&](float speed) {
        Mesh driven;
        driven.model = mesh.model;
        for (int i = 0; i < 100; ++i) {
            rig.nodes[6].translation.x = speed * float(std::max(i - 40, 0)) / 60;
            advanceSprings(rig, driven, identity, dragProfile, SpringTick3D{});
        }
        rig.nodes[6].translation.x = 0;
        const auto pose = rig.evaluate(driven);
        return pose.matrices[0][3].x + pose.matrices[3][3].x;
    };
    const auto stationary = slide(0);
    check(slide(.5f) > stationary + .0001f && slide(-.5f) < stationary - .0001f,
          "Jolt cloth follows the direction of friction on an animated capsule");

    auto mixed = soft;
    mixed["groups"].push_back(Json::parse(R"({"chains":[{"nodes":["body"],"tip":[0,-0.2,0]}],"gravity":0})"));
    mixed["colliders"]["pin"] = {{"nodeA","#7"},{"a",{0,-.19,-.004}},{"radius",.017}};
    mixed["skinContacts"] = Json::parse(R"([{"samples":[[{"node":"body","offset":[0,-0.19,0]}]],
                                         "collide":["pin"],"compliance":0.04}])");
    report = advanceSprings(rig, mesh, identity, compile(mixed), tick);
    check(report.softVertices == 6 && report.skinContacts && rig.evaluate(mesh).matrices[6][1].z < -.008f,
          "Jolt a separate strand still resolves its own skin samples");
    mixed["skinContacts"].push_back(Json::parse(R"({"a":[{"node":"body","offset":[0,-0.1,0]}],
                                                  "b":[{"node":"r","offset":[0,-0.1,0]}]})"));
    rejects([&] { compile(mixed); }, "Jolt rejects a single impulse with drivers in two solvers");
    mixed["skinContacts"][1]["anchorA"] = true;
    rejects([&] { compile(mixed); }, "Jolt cannot depend on a strand solved later");
    mixed["skinContacts"] = Json::parse(R"([{"a":[{"node":"l-mid","offset":[0,0,0]}],
                                         "b":[{"node":"body","offset":[-0.015,-0.18,0]}],
                                         "fraction":1,"compliance":0,"anchorA":true}])");
    auto isolated = soft;
    isolated["colliders"] = mixed["colliders"];
    advanceSprings(rig, mesh, identity, compile(isolated), tick);
    const auto left = rig.evaluate(mesh).matrices[1][3].x;
    report = advanceSprings(rig, mesh, identity, compile(mixed), tick);
    const auto supported = rig.evaluate(mesh);
    check(report.skinContacts && supported.matrices[6][1].x < -.005f &&
              std::abs(supported.matrices[1][3].x - left) < 1.e-6f,
          "Jolt pushes a strand through the solved sheet without a second impulse on the sheet");
    auto pressed = reactive;
    pressed["softBody"] = {{"frame","#7"},{"recovery",.07}};
    pressed["groups"][0]["fabric"]["lead"] = .025;
    const auto contactLayer = compile(pressed);
    Mesh load;
    load.model = mesh.model;
    for (int i = 0; i < 6; ++i)
        report = advanceSprings(rig, load, identity, contactLayer, tick);
    check(report.surfaceContacts && report.maxOffset > .001f,
          "Jolt surface pressure deforms the panel under a cuff");
    rig.nodes[6].translation.x = .6f;
    report = advanceSprings(rig, load, identity, contactLayer, tick);
    const float released = report.maxOffset;
    for (int i = 0; i < 120; ++i)
        report = advanceSprings(rig, load, identity, contactLayer, tick);
    check(released > .0005f && report.maxOffset < .0001f,
          "Jolt a departing cuff releases pressure without a permanent indentation");
    rig.nodes[6].translation.x = 0;

    for (auto patch : {R"({"limit":30})",R"({"prediction":0.02})",R"({"damping":1})",R"({"bend":0.4})",
                       R"({"softLimit":{"angle":15}})"}) {
        auto invalid = soft;
        invalid["groups"][0].update(Json::parse(patch));
        rejects([&] { compile(invalid); }, "Jolt rejects unused strand settings on a sheet");
    }
    for (auto patch : {R"({"frame":"l"})",R"({"substeps":0})",R"({"margins":{"bad":0.01}})"}) {
        auto invalid = soft;
        invalid["softBody"].update(Json::parse(patch));
        rejects([&] { compile(invalid); }, "Jolt invalid animated frame, step budget or collider");
    }
#endif
}
