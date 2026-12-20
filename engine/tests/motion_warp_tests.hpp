#pragma once

void motionWarpTests(Context& c, const fs::path& root, Mesh& mesh) {
    const auto profile = Json::parse(R"({
        "clip":"straight","start":0.25,"end":0.75,"node":"root","offset":[0,0,0.4],
        "maxDistance":0.35,"maxTurn":30
    })");
    const MotionWarp3D warp(c, mesh.model, profile);
    const Vec3 point(.4f, 1.75f, 1.8f);
    const auto step = [&](double from, double to) { return warp.sample({from, to, point, 30}); };
    const auto matrix = [](const MotionWarpFrame3D& f) {
        return Transform{f.rootDelta, {0, float(f.yawDelta), 0}}.matrix();
    };
    const auto near = [](Mat4 a, Mat4 b) {
        for (int i = 0; i < 4; ++i)
            if (glm::distance(a[i], b[i]) > .00002f)
                return false;
        return true;
    };
    const auto before = step(0, .125);
    check(before.rootDelta == Vec3(0, 0, .25f) && before.yawDelta == 0 && before.weight == 0 && !before.crossed,
          "outside a warp window the authored launch is unchanged");
    const auto at = step(0, .75);
    check(!at.limited && at.crossed && at.weight == 1 && at.yawDelta == 30 &&
              glm::distance(at.contact, point) < .00001f && glm::length(at.residual) < .00001f &&
              glm::distance(at.source, Vec3(0, 1.75f, 1.9f)) < .00001f,
          "solve an animated contact with a rotated local tip offset");
    auto action =
        Json::parse(R"({"clips":[{"clip":"straight"}],"loop":false,"events":[{"phase":0.75,"name":"touch"}]})");
    const AnimationPlayer3D player(c, mesh.model, action);
    const auto frame = player.step(mesh, {.seconds = .75});
    const auto actual = Vec3(matrix(at) * c.socket("driver", "root") * Vec4(0, 0, .4f, 1));
    check(frame.events.size() == 1 && glm::distance(actual, point) < .00001f,
          "warp does not move playback markers or double-apply the pose's contact");
    const auto exit = step(.75, 1);
    check(!exit.crossed && exit.yawDelta == 0 && glm::distance(exit.rootDelta, Vec3(0, 0, .5f)) < .00001f,
          "post-contact movement follows the new heading in the original local frame");
    const auto seek = step(.75, .75);
    check(seek.rootDelta == Vec3(0) && seek.yawDelta == 0 && !seek.crossed, "warped seek has no motion");
    const auto whole = matrix(step(0, 1));
    for (int ticks : {1, 7, 20, 30, 60, 120}) {
        Mat4 transform(1);
        int hits = 0;
        for (int direction : {1, -1}) {
            for (int i = 0; i < ticks; ++i) {
                const auto j = direction == 1 ? i : ticks - i;
                const auto move = step(double(j) / ticks, double(j + direction) / ticks);
                transform *= matrix(move);
                hits += move.crossed;
            }
            check(near(transform, direction == 1 ? whole : Mat4(1)) && hits == (direction == 1 ? 1 : 2),
                  "warped travel is invariant to subdivision, including a step across both boundaries and reverse");
        }
    }
    auto limit = warp.sample({0, .75, {8, 3, 0}, -190});
    check(limit.limited && limit.yawDelta == 30 && limit.yawResidual == 140 &&
              std::abs(glm::length(limit.position - Vec3(0, 0, 1.5f)) - .35f) < .00001f &&
              std::abs(limit.residual.y - 1.25f) < .00001f && limit.residual.x > 7,
          "bounded warps report the unsatisfied point and shortest-angle heading including untouched height");

    const MotionWarp3D coast(c, mesh.model, Json{{"clip", "coast"}});
    auto hold = coast.sample({.76, 1, {0, 0, 2.3f}});
    check(hold.rootDelta == Vec3(0) && hold.weight == 1, "travel-based progress keeps a planted recovery stationary");
    const MotionWarp3D spin(c, mesh.model, Json{{"clip", "spin"}, {"progress", "turn"}});
    const auto turn = spin.sample({0, 1, {0, 0, 0}, -179});
    check(turn.yawDelta == 181 && !turn.limited, "a turning-only profile keeps unwrapped travel through 180 degrees");
    rejects([&] { MotionWarp3D invalid(c, mesh.model, Json{{"clip", "spin"}}); },
            "stationary windows need explicit progress");
    for (const auto& change :
         std::array{Json{{"node", "unknown"}}, Json{{"start", .8}}, Json{{"maxTurn", -1}}, Json{{"offset", {1, 2}}},
                    Json{{"progress", "bad"}}, Json{{"maxShift", 1}}, Json{{"clip", "absent"}}}) {
        auto bad = profile;
        bad.update(change);
        rejects([&] { MotionWarp3D invalid(c, mesh.model, bad); }, "invalid motion warp profile");
    }
    rejects([&] { step(-.1, .4); }, "invalid warp input phase");
    rejects([&] { warp.sample({0, 1, Vec3(INFINITY)}); }, "nonfinite point");
    rejects([&] { warp.sample({0, 1, point, INFINITY}); }, "nonfinite yaw");
    const Json vertical{{"clip", "climb"}, {"vertical", true}, {"end", .8}, {"maxDistance", .2}};
    const MotionWarp3D ladder(c, mesh.model, vertical);
    const Vec3 ledge(.1f, 2.56f, 0);
    const auto up = ladder.sample({0, .8, ledge, 15});
    check(!up.limited && glm::distance(up.rootDelta, ledge) < .00001f && glm::distance(up.contact, ledge) < .00001f &&
              near(matrix(up) * matrix(ladder.sample({.8, 0, ledge, 15})), Mat4(1)),
          "vertical warp solves height and direction while retaining reversible local motion");
    check(ladder.sample({0, .2, ledge, 15}).rootDelta == Vec3(0) &&
              glm::length(ladder.sample({.8, 1, ledge, 15}).rootDelta) < .00001f,
          "the climb's planted preparation and recovery stay stationary");
    const auto capped = ladder.sample({0, 1, {0, 2.8f, 0}});
    check(capped.limited && std::abs(capped.residual.y - .2f) < .00001f,
          "vertical correction shares the distance limit");
    const MotionWarp3D originalHeight(c, mesh.model, Json{{"clip", "climb"}});
    check(std::abs(originalHeight.sample({0, 1, ledge}).rootDelta.y - 2.4f) < .00001f,
          "default calibration preserves extracted height");
    rejects([&] { MotionWarp3D bad(c, mesh.model, Json{{"clip", "straight"}, {"vertical", true}}); },
            "vertical warp requires an extracted height channel");
    for (auto support :
         std::array{Json{{"ankle", "root"}}, Json{{"ankle", "root"}, {"until", 0}}, Json{{"side", "l"}}}) {
        auto bad = profile;
        bad["support"] = support;
        rejects([&] { MotionWarp3D invalid(c, mesh.model, bad); }, "support needs a live leg chain and valid window");
    }

    constexpr auto scriptPath = "assets/scripts/warp.lua";
    writeJsonFile(root / "assets/warp.json", profile);
    const std::string source = R"lua(
        return {update=function(c)
            local before=c.socket("driver","root").position
            local m=c.motionWarp3D("driver","assets/warp.json",{from=0,to=.75,target={.4,1.75,1.8},yaw=30})
            assert(m.crossed and m.weight==1 and not m.limited and m.yawDelta==30)
            assert(math.abs(m.rootDelta[1]-.2)<.00001 and math.abs(m.contact[3]-1.8)<.00001)
            assert(c.socket("driver","root").position[2]==before[2])
        end}
    )lua";
    writeBytes(root / scriptPath, Bytes(source.begin(), source.end()));
    Assets assets({root});
    Script script(assets, scriptPath);
    script.call("update", c);
}
