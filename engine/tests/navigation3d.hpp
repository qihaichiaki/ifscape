// Included in the core test namespace.
void navigation3DTests() {
    struct Hall {
        World world;
        Navigation3D nav;
        Entity& box(const std::string& name, Vec3 center, Vec3 size) {
            auto& e = world.create(name);
            e.position = center;
            e.body3d.emplace().size = size;
            return e;
        }
        void ground() { box("floor", {0, -.5f, 0}, {24, 1, 12}); }
    };
    using Status = NavStatus3D;
    const Vec3 start{-8, 0, 0}, goal{8, 0, 0};
    {
        Hall h;
        auto& e=h.box("pier",{0,0,0},{5,1,9});
        e.body3d->localOffset={0,-.5f,8};
        e.body3d->offset={0,0,1};
        e.rotation.y=90;
        e.scale={4,8,2};
        h.nav.bake(h.world);
        check(h.nav.nearest({8,0,1}) && !h.nav.nearest({0,0,9}),
              "navigation uses rotated local body pivot in physical units");
    }
    {
        Hall h;
        auto& map = h.nav;
        rejects([&] { map.path(start, goal); }, "unbuilt map");
        rejects([&] { map.bake(h.world); }, "empty world");
        h.ground();
        h.box("sensor", {0, 1, 0}, {3, 2, 12}).body3d->sensor = true;
        h.box("lift", {2, 2, 0}, {2, 4, 12}).body3d->type = "kinematic";
        h.box("ignored", {-2, 2, 0}, {2, 4, 12}).body3d->category = 4;
        NavSettings3D settings;
        settings.mask = 1;
        map.bake(h.world, settings);
        auto route = map.path(start, goal);
        check(route.status == Status::ready && route.points.size() == 2 && std::abs(route.length - 16) < .01f,
              "walk across tile seams, filter sensor, moving body and category");
        check(map.nearest(start) && std::abs(map.nearest(start)->y) < .03f, "floor projection");
        check(!map.nearest({0, 2, 0}) && !map.nearest({12, 0, 0}, .1f), "bounded projection");
        check(map.path({30, 0, 0}, goal).status == Status::offMesh, "unreachable origin");
        check(map.path(goal, {30, 0, 0}).status == Status::offMesh, "unreachable goal");
        const auto saved = map.save();
        check(saved.dump().size() < 32000, "flat run compression");
        const auto loadText = [&](const std::string& json) {
            map.loadBytes({reinterpret_cast<const uint8_t*>(json.data()), json.size()});
        };
        loadText(saved.dump());
        check(map.save() == saved, "bounded asset JSON roundtrip");
        rejects([&] { loadText("{\"version\":1," + saved.dump().substr(1)); }, "duplicate field");
        rejects([&] { loadText(std::string(200, '[') + std::string(200, ']')); }, "nested asset");
        rejects([&] { loadText("[1,"); }, "truncated asset");
        const auto version = map.revision();
        const auto page = map.inspect(2, 3);
        check(page["polygonCount"] > 5 && page["polygons"].size() == 3 &&
                  page["polygons"][0] == map.inspect()["polygons"][2] && page["meshBytes"] > 0,
              "inspection page");
        rejects([&] { map.inspect(-1, 0); }, "negative polygon index");
        rejects([&] { map.inspect(0, 2049); }, "oversized polygon page");
        map.block("crate", {0, .5f, 0}, {2, 1, 3}, 33);
        const auto around = map.path(start, goal);
        check(around.status == Status::ready && around.length > 16.2f && around.points.size() > 2,
              "detour around rotated blocker");
        check(map.revision() == version + 1 && !map.nearest({0, 0, 0}, .2f), "rebuild affected tiles");
        map.block("crate", {0, .5f, 0}, {2, 1, 3}, 33);
        map.block("high", {0, 4, 0}, {2, 1, 12});
        check(map.revision() == version + 1, "identical or overhead obstacle does not invalidate routes");
        check(map.unblock("high") && !map.unblock("high"), "clear blocker by name");
        map.block("gate", {0, 1.7f, 0}, {1, .4f, 12});
        auto trapped = map.path(start, goal);
        check(trapped.status == Status::partial && !trapped.points.empty() && trapped.points.back().position.x < 0,
              "low lintel blocks whole passage, reachable edge only");
        map.unblock("crate");
        check(map.path(start, goal).status == Status::partial, "overlapping gate still present");
        check(map.save() == saved && !map.inspect()["blockers"].empty(), "static save and dynamic inspection");
        const auto stable = map.revision();
        rejects([&] { map.block("gate", {0, 1, 0}, {0, 2, 1}); }, "zero width blocker");
        const auto bad = [&](auto mutate, const char* reason) {
            Json modified = saved;
            mutate(modified);
            rejects([&] { map.load(modified); }, reason);
        };
        bad([](Json& j) { j["checksum"] = "broken"; }, "digest length");
        bad([](Json& j) { j["settings"]["radius"] = .4; }, "digest mismatch");
        bad([](Json& j) { j["settings"]["mask"] = -1; }, "negative mask");
        bad([](Json& j) { j["settings"]["mask"] = 65536; }, "overflowing mask");
        bad([](Json& j) { j["layers"][0]["runs"] = "00ff00"; }, "short layer");
        bad([](Json& j) { j["layers"][0]["runs"] = "ffff00ffff00ffff00ffff0000ff00"; }, "run overflow");
        bad([](Json& j) { j["layers"][0]["runs"] = "ff0001ff0001ff0001ff0001"; }, "cross-border connection");
        bad(
            [](Json& j) {
                j["layers"][0]["runs"] = "ff0010ff0010ff0010ff0010";
                j.erase("checksum");
                j["checksum"] = sha256(j.dump());
            },
            "unpaired portal with valid checksum");
        bad([](Json& j) { j["layers"][0]["x"] = -1; }, "negative tile");
        bad([](Json& j) { j["layers"][0]["level"] = 2147483648u; }, "tile layer overflow");
        bad([](Json& j) { j["layers"][1] = j["layers"][0]; }, "duplicate tile");
        bad([](Json& j) { j["origin"][1] = 1.e40; }, "outside coordinate range");
        bad([](Json& j) { j["layers"] = Json::array(); }, "missing tiles");
        bad([](Json& j) { j["settings"]["cell"] = 0; }, "zero resolution");
        settings.height = .3f;
        rejects([&] { map.bake(h.world, settings); }, "capsule too short");
        check(map.revision() == stable && map.path(start, goal).status == Status::partial,
              "failed modifications preserve the old live map");
        map.load(Json::parse(saved.dump()));
        check(map.revision() == stable + 1 && map.save() == saved && map.path(start, goal).status == Status::ready,
              "portable baked map replaces live state");
        map.block("fill", {0, 0, 0}, {30, 10, 20});
        check(!map.nearest(goal) && map.path(start, goal).status == Status::offMesh, "all floor tiles empty");
        map.unblock("fill");
        check(map.path(start, goal).status == Status::ready, "fully empty tiles restored");
    }
    {
        Hall h;
        h.ground();
        h.box("balcony", {0, 3, 0}, {10, .5f, 6});
        const Vec3 lower{0, 0, 0}, upper{0, 3.25f, 0};
        h.nav.bake(h.world);
        check(h.nav.nearest(lower)->y < .05f && h.nav.nearest(upper)->y > 3.2f &&
                  h.nav.path(lower, upper).status == Status::partial,
              "coincident floors stay separate");
        h.nav.block("lower gate", {0, .6f, 0}, {2, 1, 2});
        check(!h.nav.nearest(lower, .1f) && h.nav.nearest(upper, .1f), "independent floor blockers");
    }
    {
        Hall h;
        h.ground();
        for (int i = 0; i < 6; ++i) {
            const float height = .25f * (i + 1);
            h.box("step" + std::to_string(i), {i - .5f, height * .5f, 0}, {1, height, 4});
        }
        h.box("deck", {7, 1.25f, 0}, {4, .5f, 4});
        const Vec3 deck{7, 1.5f, 0};
        h.nav.bake(h.world);
        check(h.nav.path(start, deck).status == Status::ready && h.nav.path(deck, start).status == Status::ready,
              "ascending and descending stairs");
        NavSettings3D small;
        small.stepHeight = .1f;
        h.nav.bake(h.world, small);
        check(h.nav.path(start, deck).status == Status::partial, "climb limit separates floors");
    }
    {
        Hall h;
        const Vec3 vertices[] = {{-6, -2, -3}, {-6, -2, 3}, {6, 2, 3}, {6, 2, -3}};
        const uint32_t indices[] = {0, 1, 2, 2, 3, 0};
        h.nav.bake(h.world, {}, {}, {vertices, indices});
        check(h.nav.path({-5, -1.67f, 0}, {5, 1.67f, 0}).status == Status::ready &&
                  std::abs(h.nav.nearest({3, 1, 0})->y - 1) < .1f,
              "external walkable triangle surface");
        const uint32_t bad[] = {0, 1, 4};
        rejects([&] { h.nav.bake(h.world, {}, {}, {vertices, bad}); }, "bad triangle index");
        NavSettings3D slope;
        slope.slope = 10;
        rejects([&] { h.nav.bake(h.world, slope, {}, {vertices, indices}); }, "unwalkable incline");
    }
    {
        Hall h;
        h.box("west", {-8, -.5f, 0}, {6, 1, 6});
        h.box("east", {8, 2.5f, 0}, {6, 1, 6});
        const Vec3 east{8, 3, 0};
        const NavLink3D lift[] = {{"car", {-6, 0, 0}, {6, 3, 0}, false, false, 7}};
        h.nav.bake(h.world, {}, lift);
        check(h.nav.path(start, east).status == Status::partial, "disabled crossing");
        h.nav.enable("car", true);
        const auto route = h.nav.path(start, east);
        check(route.status == Status::ready && route.points.size() == 4 && route.points[1].link == "car" &&
                  !route.points[1].exit && route.points[2].exit && std::abs(route.cost - 11) < .02f &&
                  route.length > 16,
              "directed crossing between distant tiles with weighted cost");
        check(h.nav.path(east, start).status == Status::partial, "one-way crossing");
        h.nav.block("arrival", {6, 4, 0}, {.1f, 2, .1f});
        check(h.nav.path(start, east).status == Status::partial, "blocked link must not slide to a nearby exit");
        h.nav.unblock("arrival");
        NavAgent3D agent;
        Character3D actor;
        actor.feet = start;
        const auto first = agent.steer(h.nav, actor, east);
        check(first.replanned && first.move.x > .99f && !agent.steer(h.nav, actor, east).replanned,
              "reuse route for a stationary goal");
        actor.feet = {-5.8f, 0, 0};
        const auto back = agent.steer(h.nav, actor, east);
        check(back.status == Status::ready && back.move.x < -.2f && std::abs(back.target.x + 6) < .02f,
              "do not skip the boarding point after a shove");
        actor.feet = {-6, 0, 0};
        auto step = agent.steer(h.nav, actor, east);
        check(step.status == Status::link && step.link == "car" && step.move == Vec2(0) && step.target.x > 5,
              "wait for explicit link traversal");
        h.nav.enable("car", false);
        check(agent.steer(h.nav, actor, east).replanned && agent.route().status == Status::partial,
              "link changes invalidate a cached route");
        actor.feet = east;
        agent.reset();
        check(agent.steer(h.nav, actor, east).status == Status::arrived, "end of trip");
    }
    {
        Hall h;
        h.ground();
        for (int sign : {-1, 1})
            h.box(sign < 0 ? "left" : "right", {sign * 6.35f, 1, 0}, {11.35f, 2, .65f});
        h.nav.bake(h.world);
        Character3D actor;
        NavAgent3D agent;
        actor.feet = {-1.725f, 0, 3};
        const Vec3 destination{-1.725f, 0, -3};
        const auto approach = agent.steer(h.nav, actor, destination);
        check(approach.target.z > 0 && approach.target.z < 1, "route approaches the near jamb first");
        actor.feet = {0, 0, -.1f};
        const auto through = agent.steer(h.nav, actor, destination);
        check(!through.replanned && through.target.z < 0 && through.move.y < -.5f,
              "an agent displaced past a visible corner should not backtrack");
    }
    {
        Hall h;
        h.ground();
        const NavLink3D links[] = {{"east", {-7, 0, 0}, {-1, 0, 0}, true, true, 1},
                                   {"west", {1, 0, 0}, {7, 0, 0}, true, true, 1}};
        h.nav.bake(h.world, {}, links);
        const auto express = h.nav.path(start, goal);
        check(express.points.size() == 6 && express.points[1].link == "east" && express.points[3].link == "west" &&
                  std::abs(express.cost - 6) < .01f && std::abs(express.length - 16) < .01f,
              "compose cheap crossings on connected ground");
        const auto back = h.nav.path(goal, start);
        check(back.points.size() == 6 && back.points[1].link == "west" && back.points[3].link == "east" &&
                  std::abs(back.cost - 6) < .01f,
              "reverse a chained trip");
        h.nav.enable("west", false);
        check(std::abs(h.nav.path(start, goal).cost - 11) < .01f, "invalidate intermediate crossing costs");
    }
    {
        Hall h;
        h.ground();
        auto& orb = h.box("orb", {-2, 1.2f, 0}, {2.4f, 2.4f, 2.4f});
        orb.body3d->shape = "sphere";
        auto& arch = h.box("arch", {2, 1.5f, 5}, {1, 3, 1});
        arch.body3d->shape = "capsule";
        arch.body3d->offset = {0, 0, -5};
        arch.rotation.z = 32;
        h.nav.bake(h.world);
        const auto path = h.nav.path(start, goal);
        check(path.status == Status::ready && path.points.size() > 2 && !h.nav.nearest({2, 0, 0}, .1f),
              "sphere and rotated world-offset capsule appear in the baked floor plan");
    }
    {
        Hall h;
        h.ground();
        h.nav.bake(h.world);
        Character3D actor;
        NavAgent3D agent;
        actor.feet = start;
        actor.velocity = {4, 0, 0};
        NavNeighbor3D other[] = {{start + Vec3(3, 0, 0), {-4, 0, 0}}};
        auto step = agent.steer(h.nav, actor, goal, {}, other);
        check(step.move.x > 0 && glm::length(step.move) <= 1.0001f && std::abs(step.move.y) > .05f,
              "adaptive steering around an approaching character");
        other[0].feet.y = 3;
        check(agent.steer(h.nav, actor, goal, {}, other).move.x > .99f, "ignore upstairs traffic");
    }
}
