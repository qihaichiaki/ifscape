#pragma once

// Real clips with deliberately simple, known features let the tests check
// exact search, ties, and blend weights independently of the Python baker.
Json matchFixture(Assets& assets, const animation::Rig& rig, const std::string& file) {
    auto index = Json::parse(R"({
      "version":1, "nodes":["ball_l","ball_r","pelvis"],"sampleRate":24,"horizons":[0.2,0.4,0.6],
      "weights":{"pose":1,"poseVelocity":1,"velocity":1,"turn":0.1,"path":1,"facing":1},
      "scales":{"pose":1,"poseVelocity":1,"velocity":1,"turn":60,"path":1,"facing":1},
      "settings":{"interval":0.025,"fade":0.2,"bias":0.02,"minRate":0.5,"maxRate":1.5},
      "clips":[{"clip":"Idle_Loop","velocity":[0,0]}, {"clip":"Walk","velocity":[0,1]},
               {"clip":"Jog","velocity":[0,5]}, {"clip":"Sprint","velocity":[0,9]}]
    })");
    const auto& bytes = assets.bytes(file);
    index["modelSha256"] = sha256({reinterpret_cast<const char*>(bytes.data()), bytes.size()});
    for (auto& clip : index["clips"]) {
        const auto seconds = double(rig.clips().at(clip.at("clip").get<std::string>()).duration);
        const auto n = int(std::ceil(seconds * 24 - 1.e-5));
        const auto speed = clip["velocity"][1].get<float>();
        clip["duration"] = seconds;
        for (int i = 0; i <= n; ++i) {
            animation::MotionFeatures row{};
            row[0] = float(i) / n;
            row[19] = speed;
            for (int h = 0; h < 3; ++h) {
                row[22 + h * 2] = speed * index["horizons"][h].get<float>();
                row[28 + h * 2] = 1;
            }
            row[33] = speed == 0 ? 1.f : 0.f;
            row[34] = 1 - row[33];
            clip["rows"].push_back(row);
        }
    }
    return index;
}

void matchSearchTests(const animation::MotionDatabase& db) {
    size_t checked = 0, pruned = 0;
    for (int i = 0; i < 200; ++i) {
        MotionQuery3D query;
        query.velocity = {0, float((i * 127) % 317 - 30) / 31};
        auto& joints = query.pose.emplace();
        joints[0].position.x = float((i * 61) % 127) / 127;
        const auto found = db.choose(query, {}, 0);
        const auto& info = found.evidence;
        double best = std::numeric_limits<double>::infinity();
        size_t winner = 0, candidates = 0;
        const auto square = [](double x) { return x * x; };
        for (const auto& clip : db.clips)
            for (size_t row = clip.first; row < clip.first + clip.intervals; ++row) {
                const auto& sample = db.rows[row];
                double cost =
                    square(double(sample[0]) - joints[0].position.x) + square(double(sample[19]) - query.velocity.y);
                for (int h = 0; h < 3; ++h)
                    cost += square(double(sample[22 + h * 2]) - query.velocity.y * db.horizons[h]);
                if (cost + 1.e-9 < best) {
                    best = cost;
                    winner = row;
                }
                ++candidates;
            }
        check(found.change && info.observed && info.row == winner && std::abs(info.selected.total() - best) < 1.e-8 &&
                  info.evaluated + info.pruned == candidates,
              "motion search agrees with a blind scan over all candidate frames");
        checked += info.evaluated;
        pruned += info.pruned;
    }
    check(checked > 0 && pruned > 0, "trajectory boxes actually discard candidates");
}

void matchStartTests(animation::MotionDatabase db) {
    db.bias = 20; // emulate a library with little velocity cost at walking speed
    MotionQuery3D query;
    query.velocity = {0, .5f};
    auto walk = db.choose(query, 0, 0);
    check(walk.change && walk.track == 1 && walk.evidence.bias == 0,
          "a feasible slow step can leave idle despite a strong posture and continuation preference");
    auto& feet = query.pose.emplace();
    feet[0].position.x = .5f;
    query.velocity = {0, .4f};
    check(!db.choose(query, 0, 0).change && !db.choose(query, 1, .2).change,
          "near the minimum walking speed, neither idle nor an existing stride chatters");
    query.velocity = {0, 0};
    const auto stop = db.choose(query, 1, .2);
    check(stop.change && stop.track == 0 && stop.evidence.observed && stop.evidence.bias == 0,
          "post-IK feedback cannot trap a stopped actor in a motionless stride");
    auto landing = db;
    for (size_t i = 0; i < landing.clips[0].intervals; ++i)
        landing.rows[i][9] = 5;
    check(landing.choose(query, {}, 0).track == 0,
          "an airborne pose resembling a stride lands on idle immediately at zero velocity");
    landing.factors[2] = landing.factors[4] = 0;
    check(landing.choose(query, {}, 0).track == 1, "a deliberate pose-only entry remains unrestricted");
    query.velocity = {0, 1};
    query.goal = MotionGoal3D{{0, 0}, 0, 100, 0};
    check(!db.choose(query, 0, .1).change, "a braking impulse with no sustained travel cannot force a last step");
    query.goal.reset();
    query.velocity = {0, -1};
    check(!db.choose(query, 0, .1).change, "a forward-only library cannot force a step in reverse");
    query.velocity = {0, 1};
    db.factors[2] = db.factors[4] = 0;
    check(!db.choose(query, 0, .1).change, "an intentional pose-only search leaves travel unrestricted");
}

void matchStrideTests(Context& c, Mesh mesh, Json index) {
    index["clips"][1]["stance"] = "Idle_Loop";
    MotionMatching3D match(c, mesh.model, index);
    MotionQuery3D query;
    query.velocity = {0, .125f};
    auto frame = match.step(c, mesh, query, .05);
    check(frame.clip == "Walk" && frame.rate == .5 && frame.strideScale == .25f && mesh.blendAnimation == "Idle_Loop" &&
              mesh.blendLoop && mesh.blendWeight == .75f && std::abs(frame.rootDelta.z - .00625f) < 1.e-6f,
          "a fresh slow step keeps its cadence and shortens actual travel and the visual stride");
    // Simulate a narrow measured pose close to phase zero of every full step.
    query.pose.emplace()[0].position.x = 0;
    for (int i = 0; i < 60; ++i) {
        frame = match.step(c, mesh, query, .05);
        check(!frame.changed && frame.clip == "Walk" && frame.strideScale == .25f,
              "a compressed pose does not rewind the same walking loop");
    }
    auto held = mesh;
    const auto stop = match.step(c, mesh, {}, .05);
    check(stop.changed && stop.clip == "Idle_Loop" && mesh.blendAnimation.empty() &&
              MotionMatching3D::inspect(held)->strideScale == .25f && held.blendAnimation == "Idle_Loop",
          "stopping exits the shortened step without changing a checkpoint");
    query.velocity = {0, .02f};
    check(match.step(c, mesh, query, .05).clip == "Idle_Loop", "minor velocity noise cannot start a shortened step");
}

void matchDirectionTests(Context& c, Mesh mesh, Json index) {
    auto& walk = index["clips"][1];
    walk["bidirectional"] = true;
    MotionMatching3D match(c, mesh.model, index);
    MotionQuery3D query;
    query.velocity = {0, -1};
    auto back = match.step(c, mesh, query, .01);
    check(back.clip == "Walk" && back.rate == -1 && std::abs(back.time - back.duration + .01) < 1.e-6 &&
              std::abs(back.rootDelta.z + .01f) < 1.e-6f && back.decision.selected.total() < 1.e-8 &&
              glm::distance(back.decision.matched.back(), Vec3(0, -.6f, 0)) < 1.e-6f,
          "a reverse step wraps the source clock and returns signed motion, phase and search evidence");
    query.velocity = {0, 1};
    auto forward = match.step(c, mesh, query, .02);
    check(forward.searched && forward.decision.reason == "reverse" && !forward.changed && forward.from.empty() &&
              forward.rate == 1 && std::abs(forward.time - .01) < 1.e-6 && std::abs(forward.elapsed - .03) < 1.e-6,
          "an abrupt reversal reconsiders travel immediately without reselecting or blending the same pose");

    for (auto& row : walk["rows"])
        row[9] = 2 * row[0].get<float>();
    auto& joint = query.pose.emplace()[0];
    joint.position.x = .5f;
    joint.velocity.x = -1;
    query.velocity = {0, -1};
    MotionMatching3D observed(c, mesh.model, index);
    auto crossing = observed.step(c, mesh, query, 0);
    check(crossing.clip == "Walk" && crossing.rate == -1 && std::abs(crossing.phase - .5) < .001 &&
              crossing.decision.selected.total() < 1.e-8,
          "reverse matching mirrors joint velocities while retaining their original pose and source row");
    // A hand-authored backwards loop wins even with a slightly higher
    // pose cost than the virtual fallback.
    auto& native = index["clips"][2];
    native["velocity"] = {0, -1};
    for (auto& row : native["rows"]) {
        row[19] = -1;
        for (int i = 0; i < 3; ++i)
            row[22 + 2 * i] = -index["horizons"][i].get<float>();
        row[9] = -.9f;
    }
    MotionMatching3D authored(c, mesh.model, index);
    check(authored.step(c, mesh, query, 0).clip == "Jog",
          "a matching authored direction takes priority over rewinding");

    // An authored pair without a virtual fallback. Two samples occupy the
    // same pose but only the second half has the reversed joint velocity.
    walk.erase("bidirectional");
    index["settings"]["interval"] = .25;
    for (auto& row : walk["rows"]) {
        row[33] = row[0];
        row[0] = 0;
        row[9] = 1;
    }
    for (auto& row : native["rows"]) {
        row[9] = row[0].get<float>() < .5f ? 1 : -1;
        row[0] = 0;
    }
    MotionMatching3D pair(c, mesh.model, index);
    query = {};
    query.velocity = {0, 1};
    forward = pair.step(c, mesh, query, .05);
    auto checkpoint = mesh;
    query.velocity.y = -.75f;
    query.pose.emplace()[0].velocity.x = .5f;
    back = pair.step(c, mesh, query, .02);
    check(forward.clip == "Walk" && back.searched && back.changed && back.from == "Walk" && back.clip == "Jog" &&
              back.phase >= .5 && back.rate == .75 && std::abs(back.decision.selected.pose - .0625) < .00001 &&
              std::abs(back.rootDelta.z + .015f) < .00001f,
          "match opposite authored derivatives on the first accepted step, with incoming root ownership");
    check(std::abs(back.support.x - .035 / forward.duration * (1 - back.fadeWeight)) < .00001,
          "the fading source follows accepted motion instead of continuing away from it");
    query.velocity.y = -.25f;
    back = pair.step(c, mesh, query, .02);
    check(!back.searched && std::abs(back.support.x - .030 / forward.duration * (1 - back.fadeWeight)) < .00001 &&
              MotionMatching3D::inspect(checkpoint)->clip == "Walk",
          "follow deceleration inside the fade and retain the regular search cadence");
    query = {};
    query.velocity.x = 1;
    check(!pair.step(c, checkpoint, query, .01).searched, "a sideways request does not trigger an opposite step");
    query = {};
    query.velocity.y = 1;
    pair.step(c, checkpoint, query, .21);
    query.velocity.y = 0;
    query.goal = MotionGoal3D{{0, -1}};
    const auto zero = pair.step(c, checkpoint, query, .02);
    check(zero.searched && zero.clip == "Jog" && zero.rootDelta == Vec3(0),
          "a committed reversal through zero speed can choose the next step without walking in place");

    // Only Walk has a shortening pose for slow shuffling. Switch into the
    // authored backward gait when it fits without reflecting the foot twice.
    index["settings"]["interval"] = 0;
    walk["bidirectional"] = true;
    walk["stance"] = "Idle_Loop";
    MotionMatching3D fallback(c, mesh.model, index);
    query = {};
    query.velocity.y = -.2f;
    const auto shuffle = fallback.step(c, mesh, query, .02);
    query.velocity.y = -1;
    query.pose.emplace()[0].velocity.x = -1;
    back = fallback.step(c, mesh, query, .02);
    check(shuffle.clip == "Walk" && shuffle.rate == -.5 && back.clip == "Jog" && back.rate == 1 && back.phase >= .5 &&
              back.decision.selected.pose < 1.e-8,
          "keep the measured foot direction when accelerating from virtual to authored reverse motion");
}

void matchTurnTests(animation::Rig rig, Json index) {
    // Two turning steps with a short planted pause between them. Only
    // the final stationary suffix may start another copy of the turn.
    auto& clip = index["clips"][3];
    clip.erase("velocity");
    clip["next"] = "Idle_Loop";
    const auto root = std::make_shared<animation::RootCurve>();
    root->keys = {{0, {}}, {.25, {0, 0, 45}}, {.375, {0, 0, 45}}, {.625, {0, 0, 90}}, {1, {0, 0, 90}}};
    animation::ClipLibrary::Entries entries;
    for (auto& item : index["clips"])
        entries[item["clip"].get<std::string>()].duration = item["duration"].get<float>();
    entries["Sprint"].root = root;
    rig.library = std::make_shared<animation::ClipLibrary>(std::move(entries));
    const auto duration = clip["duration"].get<double>();
    auto& samples = clip["rows"];
    for (size_t j = 0; j < samples.size(); ++j) {
        const auto phase = double(j) / (samples.size() - 1);
        auto& row = samples[j];
        row[19] = row[22] = row[24] = row[26] = 0;
        row[33] = row[34] = 1;
        if (phase < .25 || (phase > .375 && phase < .625)) {
            row[20] = 90;
            for (size_t h = 0; h < 3; ++h) {
                const auto angle = glm::radians(90 * index["horizons"][h].get<double>());
                row[27 + 2 * h] = std::sin(angle);
                row[28 + 2 * h] = std::cos(angle);
            }
        }
    }
    const animation::MotionDatabase db(rig, "turn", index);
    MotionQuery3D q;
    q.turnRate = 90;
    const auto repeated = db.choose(q, 3, .8 * duration);
    check(repeated.change && repeated.track == 3 && repeated.time < .625 * duration &&
              repeated.evidence.reason == "repeat",
          "a new same-direction turn steps out of the completed hold");
    check(db.choose(q, 3, .3125 * duration).evidence.reason != "repeat",
          "a planted pause inside a turn still belongs to the active step");
    samples.back()[33] = 0;
    const animation::MotionDatabase single(rig, "turn", index);
    check(single.choose(q, 3, .8 * duration).evidence.reason != "repeat", "single support is not a stable turn exit");
    q.goal = MotionGoal3D{};
    check(db.choose(q, 3, .8 * duration).evidence.reason != "repeat", "no extra step at the requested heading");
    q.goal.reset();
    q.turnRate = -90;
    check(db.choose(q, 3, .8 * duration).evidence.reason != "repeat", "opposite input does not restart a left turn");
}

void matchMarkerTests(Context& c, Mesh mesh, Json index) {
    auto& track = index["clips"][1];
    const auto length = track["duration"].get<double>();
    track["bidirectional"] = true;
    track["events"] =
        Json::array({{{"name", "quiet"}, {"phase", .15 / length}, {"minSpeed", 2.}},
                     {{"name", "step"}, {"tag", "ball_r"}, {"phase", .18 / length}, {"reversePhase", .16 / length}},
                     {{"name", "seam"}, {"phase", 0.}},
                     {{"name", "step"}, {"tag", "ball_l"}, {"phase", .05 / length}, {"reversePhase", .12 / length}}});
    const MotionMatching3D match(c, mesh.model, index);
    MotionQuery3D walk;
    walk.velocity = {0, 1};
    const auto left = match.step(c, mesh, walk, .05);
    check(left.events.size() == 1 && left.events[0].tag == "ball_l" && left.events[0].fraction == 1,
          "first matching tick reports the end marker, never the seek or loop start");
    c.frozen = true;
    const auto held = match.step(c, mesh, walk, .15);
    c.frozen = false;
    check(held.events.empty() && match.step(c, mesh, walk, 0).events.empty(),
          "paused and zero-length steps cannot deliver the previous event twice");
    const auto right = match.step(c, mesh, walk, .15);
    check(right.events.size() == 1 && right.events[0].tag == "ball_r" &&
              std::abs(right.events[0].fraction - .13 / .15) < 1.e-6,
          "matching honors minSpeed and exact half-open step boundaries");
    walk.velocity = {0, -1};
    const auto back = match.step(c, mesh, walk, .25);
    check(back.events.size() == 3 && back.events[0].tag == "ball_r" && back.events[1].tag == "ball_l" &&
              back.events[2].name == "seam" && std::abs(back.events[0].phase - .16 / length) < 1.e-6 &&
              std::abs(back.events[1].fraction - .32) < 1.e-6 && std::abs(back.events[2].fraction - .8) < 1.e-6,
          "reverse playback enters the far edge of each support window before wrapping the seam");
    MotionMatching3D::reset(mesh);
    walk.velocity = {0, 1};
    walk.pose.emplace()[0].position.x = .6f;
    check(match.step(c, mesh, walk, .001).events.empty(),
          "seeking to a matching mid-stride pose does not fire earlier markers");
    MotionMatching3D::reset(mesh);
    match.step(c, mesh, {}, .03);
    walk.pose->at(0).position.x = 0;
    const auto mixed = match.step(c, mesh, walk, .24);
    check(mixed.events.size() == 1 && mixed.events[0].tag == "ball_r" && mixed.suppressedEvents == 1 &&
              mixed.fadeWeight == 1,
          "a long tick tests the incoming pose weight at each marker, including after the fade completes");
}

void matchScriptTests(Context& c, const fs::path& root, Json index) {
    index["clips"][2]["events"] = Json::array(
        {{{"name", "step"}, {"tag", "ball_l"}, {"phase", .04 / index["clips"][2]["duration"].get<double>()}}});
    constexpr auto file = "assets/scripts/matching.lua";
    const std::string source = R"lua(
        local asset="assets/matching.json"
        return {
            update=function(c)
                assert(c.motionMatch3D("a")==nil)
                local idle=c.motionMatch3D("a",asset,nil,.1)
                assert(idle.clip=="Idle_Loop" and idle.decision.reason=="initial")
                local joint={position={0,0,0},velocity={0,0,0}}
                local q={velocity={0,5},turnRate=0,pose={joint,joint,joint},
                         trajectory={{0,1,0},{0,2,0},{0,3,0}}}
                local a=c.motionMatch3D("a",asset,q,{seconds=.1,output="motion"})
                assert(not a.decision and a.clip=="Jog" and a.support[1]==.5 and a.rootDelta[3]==.5)
                assert(#a.events==0 and a.suppressedEvents==1)
                local info=c.motionMatch3D("a").decision
                assert(info.observed and info.reason=="match" and info.evaluated>0 and info.pruned>0)
                assert(#info.desired==3 and info.matched[3][2]==3 and info.selected.total<info.continuing.total)
                assert(c.animationGraph3D("a")==nil)
                c.animationGraph3D("a",false)
                local steps=c.motionMatch3D("b",asset,q,{seconds=.08,output="events"})
                assert(#steps==1 and steps[1].tag=="ball_l" and math.abs(steps[1].fraction-.5)<1e-6)
                assert(c.motionMatch3D("b",asset,q,{output="pose"})==nil)
                c.motionMatch3D("b",false)
                assert(c.motionMatch3D("b")==nil)
                c.state.match=c.motionMatch3D("a")
            end,
            draw=function(c)
                assert(c.motionMatch3D("a").time==c.state.match.time)
            end
        }
    )lua";
    writeJsonFile(root / "assets/matching.json", index);
    writeBytes(root / file, Bytes(source.begin(), source.end()));
    Assets assets({root});
    Script script(assets, file);
    script.call("update", c);
    script.call("draw", c);
#ifdef IFSCAPE_DEV
    animation::Sockets cache;
    Json args{{"id", "a"}};
    const auto sample = [&] { return playtest::sampleMotion(args, assets, cache, c.world, false, nullptr); };
    const auto observed = sample();
    check(!observed.contains("graph") && observed.at("matching") == c.state.at("match"),
          "playtest and Lua observe the same last query and blended pose");
    args["settings"] = {{"animation", "Walk"}};
    check(!sample().contains("matching") && MotionMatching3D::inspect(*c.world.get("a").mesh)->clip == "Jog",
          "a manual preview leaves live matching state alone");
#endif
    constexpr auto bad = "assets/scripts/matching-denied.lua";
    const std::string denied = R"(return {update=function() end,draw=function(c) c.motionMatch3D("a",false) end})";
    writeBytes(root / bad, Bytes(denied.begin(), denied.end()));
    Script readOnly(assets, bad);
    rejects([&] { readOnly.call("draw", c); }, "draw cannot mutate motion matching");
    for (const auto* argsText :
         {"{velocity={1}}", "{turn=2}", "{pose={1,2,3}}", "{trajectory={{1,2}}}",
          "{goal={velocity={0,1},turnSpeed=-1}}", "{goal={yaw=30}}", "nil,{output='markers'}", "nil,{seconds=.3}"}) {
        const auto invalid = std::string(R"(return {update=function(c) c.motionMatch3D("b","assets/matching.json",)") +
                             argsText + ") end}";
        writeBytes(root / bad, Bytes(invalid.begin(), invalid.end()));
        Assets reloaded({root});
        Script invalidScript(reloaded, bad);
        rejects([&] { invalidScript.call("update", c); }, "malformed match query must fail");
        check(!MotionMatching3D::inspect(*c.world.get("b").mesh), "a rejected match query never claims a pose");
    }
}

void matchTransferTests(Context& c, Json index) {
    auto& a = *c.world.get("a").mesh;
    auto& b = *c.world.get("b").mesh;
    const auto original = a, other = b;
    index["clips"][1]["stance"] = "Idle_Loop";
    const MotionMatching3D matcher(c, a.model, index);
    auto data = Json::parse(R"({
        "inputs":{"air":false},"initial":"start",
        "states":{"start":{"clip":"Idle_Loop"},"jump":{"clip":"Jump_Loop"}},
        "transitions":[{"name":"leave","from":"start","to":"jump","when":{"air":true},
                        "blend":"inertial","fade":0.09}]})");
    const AnimationGraph3D graph(c, a.model, data);
    const auto point = [&](const char* id, const char* bone) { return Vec3(c.socket(id, bone)[3]); };
    MotionQuery3D q;
    q.velocity = {0, .3f};
    for (int i = 0; i < 34; ++i)
        matcher.step(c, a, q);
    const auto walking = MotionMatching3D::inspect(a).value();
    b = a;
    const auto toe = point("a", "ball_l"), palm = point("a", "hand_r");
    const auto leap = graph.step(c, a, {{"air", true}}, .0001);
    check(leap.entered && leap.state == "jump" && leap.lastTransition && leap.lastTransition->rule == "leave" &&
              leap.lastTransition->from == walking.clip && leap.lastTransition->fromPhase == walking.phase &&
              leap.lastTransition->fromSeconds == walking.elapsed && leap.lastTransition->inertial &&
              glm::distance(palm, point("a", "hand_r")) < .003f && glm::distance(toe, point("a", "ball_l")) < .003f,
          "take off from the matched base and corrected stance instead of the graph's initial state");
    check(MotionMatching3D::inspect(b)->elapsed == walking.elapsed &&
              glm::distance(toe, point("b", "ball_l")) < .00001f,
          "a transfer cannot attenuate a checkpoint's foot correction");
    const auto quick = matcher.step(c, a, q, 0);
    check(quick.from == "Jump_Loop" && quick.fadeWeight == 0 && quick.decision.observed && quick.rootDelta == Vec3(0) &&
              glm::distance(toe, point("a", "ball_l")) < .003f,
          "an immediate return resumes the live foot path without consuming motion");
    const auto direct = graph.step(c, a, Json::object(), .001);
    check(direct.state == "start" && direct.lastTransition && direct.lastTransition->rule.empty() &&
              direct.lastTransition->interrupted &&
              direct.lastTransition->duration == index["settings"]["fade"].get<double>(),
          "direct entry falls back to the database duration with no fabricated rule");

    for (int i = 0; i < 20; ++i)
        graph.step(c, a, {{"air", true}});
    b = a;
    const auto foot = point("a", "ball_r");
    const auto landed = matcher.step(c, a, q, 0);
    check(landed.fadeWeight == 0 && landed.contactWeight == 0 && landed.from == "Jump_Loop" &&
              glm::distance(foot, point("a", "ball_r")) < .00001f,
          "a zero step after flight retains the current pose before grounding");
    const auto next = matcher.step(c, a, q, .01);
    check(next.from == landed.from && next.fadeWeight > 0 && next.contactWeight > 0 && next.contactWeight < 1 &&
              next.rootDelta.z > 0 && glm::distance(foot, point("b", "ball_r")) < .00001f,
          "incoming motion owns root travel while approaching the ground");
    const auto done = matcher.step(c, a, q, .2);
    check(done.from.empty() && done.contactWeight == 1 && done.fadeWeight == 1, "transfer has a bounded lifetime");
    data["transitions"][0]["fade"] = 0;
    data["transitions"][0].erase("blend");
    const AnimationGraph3D cut(c, a.model, data);
    const auto instant = cut.step(c, a, {{"air", true}});
    check(instant.fadeWeight == 1 && !a.graph->correction && !a.graph->transition,
          "explicit cuts discard outgoing contact and pose history");
    a = original;
    b = other;
}

void matchedContactTests(Context& c, const animation::Rig& rig, Json index) {
    auto& a = *c.world.get("a").mesh;
    auto& b = *c.world.get("b").mesh;
    const auto original = a, other = b;
    index["feet"] = {{"left", "foot_l"}, {"right", "foot_r"}, {"lead", .12}, {"maxShift", .24}};
    Mesh sample = a;
    // Real FK samples for the correction path. The synthetic scalar test
    // channels used for the brute-force search are not foot positions.
    for (auto& clip : index["clips"]) {
        sample.animation = clip.at("clip").get<std::string>();
        sample.loop = true;
        auto& rows = clip["rows"];
        for (size_t i = 0; i < rows.size(); ++i) {
            sample.time = float(clip.at("duration").get<double>() * i / (rows.size() - 1));
            const auto pose = rig.evaluate(sample);
            for (size_t n = 0; n < 3; ++n) {
                const auto node = rig.nodeNames.at(index["nodes"][n].get<std::string>());
                const auto p = Vec3(pose.matrices[node][3]);
                for (int k = 0; k < 3; ++k)
                    rows[i][3 * n + k] = p[k];
                if (n < 2)
                    rows[i][33 + n] = p.y < .03f ? 1.f : 0.f;
            }
        }
    }
    auto bad = index;
    bad["feet"]["right"] = "calf_r";
    rejects([&] { MotionMatching3D invalid(c, a.model, bad); }, "reject a binding that skips the foot joint");
    bad = index;
    bad["feet"]["settle"] = 1;
    rejects([&] { MotionMatching3D invalid(c, a.model, bad); }, "settling requires a boolean option");
    const auto key = [&](const std::string& node) { return "#" + std::to_string(rig.resolve(node, a.model)); };
    bad = index;
    bad["nodes"][1] = key(index["nodes"][0].get<std::string>());
    rejects([&] { MotionMatching3D invalid(c, a.model, bad); },
            "a name and its index cannot claim different contact slots");
    // Run the full matching correction with explicit node addresses. An
    // index accepted at load time must still move the solved limbs.
    for (auto& node : index["nodes"])
        node = key(node.get<std::string>());
    for (const auto* side : {"left", "right"})
        index["feet"][side] = key(index["feet"][side].get<std::string>());
    index["feet"]["left"] = {{"hip", key("thigh_l")}, {"knee", "calf_l"}, {"ankle", key("foot_l")}};
    bad = index;
    bad["feet"]["left"]["knee"] = "calf_r";
    rejects([&] { MotionMatching3D invalid(c, a.model, bad); }, "a matching leg cannot use the opposite knee");
    bad = index;
    bad["feet"]["left"]["knee"] = "thigh_l";
    rejects([&] { MotionMatching3D invalid(c, a.model, bad); }, "an index alias cannot double as another pivot");
    bad = index;
    bad["feet"]["left"].erase("hip");
    rejects([&] { MotionMatching3D invalid(c, a.model, bad); }, "matching needs both explicit pivots");
    matchTransferTests(c, index);
    const MotionMatching3D matcher(c, a.model, index);
    MotionQuery3D query;
    query.velocity = {0, 1};
    query.contactWeight = 1.1f;
    rejects([&] { matcher.step(c, a, query); }, "contact weight must be in range");
    const auto socket = [&](const char* actor, const char* bone) { return Vec3(c.socket(actor, bone)[3]); };
    float maximum = 0;
    for (int i = 0; i < 92; ++i) {
        query.contactWeight = 0;
        const auto nominal = matcher.step(c, b, query);
        query.contactWeight = 1;
        const auto adjusted = matcher.step(c, a, query);
        check(nominal.contactWeight == 0 && adjusted.contactWeight == 1 && nominal.time == adjusted.time &&
                  nominal.rootDelta == adjusted.rootDelta && adjusted.phase == nominal.phase && a.constraints.empty(),
              "contact correction changes neither playback timing nor user constraint ownership");
        for (const auto* bone : {"ball_l", "ball_r"}) {
            const auto moved = socket("a", bone);
            const auto plain = socket("b", bone);
            const auto matrix = rig.evaluate(a).matrices.at(rig.nodeNames.at(bone));
            check(glm::distance(moved, Vec3(matrix[3])) < 1.e-5f && glm::distance(socket("a", bone), moved) < 1.e-5f,
                  "socket cache distinguishes matching weights on meshes with identical clip times");
            maximum = std::max(maximum, glm::distance(moved, plain));
        }
    }
    check(maximum > .005f && maximum < .26f, "stance adapts visibly within its displacement budget");
    b = a;
    const auto frozen = socket("b", "ball_l");
    query.velocity = {0, 5};
    matcher.step(c, a, query, .05);
    query.velocity = {0, 0};
    const auto before = socket("a", "ball_l");
    auto interrupted = matcher.step(c, a, query, .0001);
    check(interrupted.changed && glm::distance(before, socket("a", "ball_l")) < .01f &&
              glm::distance(frozen, socket("b", "ball_l")) < .00001f,
          "interrupted ankle plans are continuous and checkpoint histories stay independent");
    query.contactWeight = .5f;
    const auto partial = matcher.step(c, a, query, .05);
    check(partial.contactWeight == .5f, "artists can attenuate ankle correction for a blended clip");
    const auto ankle = socket("a", "foot_l");
    auto& rule = a.constraints.emplace_back();
    rule.type = "reach";
    rule.node = "foot_l";
    rule.target = ankle + Vec3(0, .025f, 0);
    check(glm::distance(socket("a", "foot_l"), rule.target) < 1.e-4f,
          "explicit user reach runs after matched motion, including during a blend");
    a.constraints.clear();
    query.velocity = {0, 1};
    const auto resumed = matcher.step(c, a, query, .2);
    check(resumed.footOffsets[0] == Vec2(0) && resumed.footOffsets[1] == Vec2(0),
          "a long step forgets stale ground anchors");
    a = original;
    index["feet"]["settle"] = true;
    index["settings"]["fade"] = .12;
    const MotionMatching3D stepping(c, a.model, index);
    query.contactWeight = 1;
    for (int i = 0; i < 27; ++i)
        stepping.step(c, a, query, .025);
    query.velocity = {0, 0};
    float highest[2]{};
    for (int i = 0; i < 24; ++i) {
        const auto resting = stepping.step(c, a, query, .025);
        check(resting.clip == "Idle_Loop" && resting.rootDelta == Vec3(0) && a.constraints.empty(),
              "return steps leave the controller and authored constraints alone");
        highest[0] = std::max(highest[0], socket("a", "ball_l").y);
        highest[1] = std::max(highest[1], socket("a", "ball_r").y);
        if (i == 6)
            b = a;
    }
    check(highest[0] > .045f && highest[1] > .045f && socket("a", "ball_l").y < .025f &&
              socket("a", "ball_r").y < .025f,
          "opposite stance transfers both feet and comes to a rest");
    const auto heldFoot = socket("a", "ball_r");
    const auto movingFoot = socket("b", "ball_r");
    query.velocity = {0, 1};
    const auto restart = stepping.step(c, b, query, .0001);
    check(restart.changed && restart.clip == "Walk" && glm::distance(socket("b", "ball_r"), movingFoot) < .01f &&
              glm::distance(socket("a", "ball_r"), heldFoot) < 1.e-5f,
          "a late interruption resumes the live step independently of the finished torso fade and checkpoint");
    a = original;
    b = other;
}

void motionMatchingTests(Context& c, const fs::path& root) {
    auto& mesh = *c.world.get("a").mesh;
    const auto initial = mesh;
    Assets assets({root});
    const auto rig = animation::Rig::load(assets, mesh.model);
    const auto index = matchFixture(assets, rig, mesh.model);
    const MotionMatching3D match(c, mesh.model, index);
    const animation::MotionDatabase db(rig, mesh.model, index);
    check(match.size() == db.rows.size() && match.horizons() == db.horizons,
          "index carries its authored sample schedule");
    matchSearchTests(db);
    matchStartTests(db);
    matchStrideTests(c, mesh, index);
    matchDirectionTests(c, mesh, index);
    matchMarkerTests(c, mesh, index);
    matchTurnTests(rig, index);
    matchedContactTests(c, rig, index);
    MotionQuery3D corner;
    corner.velocity = {1, 0};
    corner.goal = MotionGoal3D{{1, 0}, 90, 0, 450};
    const auto forecast = db.choose(corner, {}, 0).evidence.desired;
    const auto last = forecast[2] - forecast[1];
    check(forecast[0].z == 90 && glm::distance(last, Vec3(0, .2f, 0)) < 1.e-5f,
          "goal trajectory subtracts the controller's future turn exactly once");
    corner.trajectory = forecast;
    rejects([&] { match.step(c, mesh, corner); }, "motion prediction cannot use both goal and trajectory");
    auto bad = [&](const char* path, Json value) {
        auto altered = index;
        altered[Json::json_pointer(path)] = std::move(value);
        try {
            MotionMatching3D rejected(c, mesh.model, altered);
        } catch (const std::exception& error) {
            const std::string_view message(error.what());
            check(message.find(mesh.model) != message.npos && message.find(path) != message.npos,
                  "malformed motion index reports the model and offending location");
            return;
        }
        check(false, "invalid motion index accepted");
    };
    bad("/modelSha256", "stale");
    bad("/nodes/1", "ball_l");
    bad("/clips/0/rows/0", Json::array());
    bad("/clips/1/duration", 3.1);
    bad("/clips/2/next", "gone");
    bad("/clips/1/stance", "Jog");
    bad("/clips/1/stance", "gone");
    bad("/clips/0/stance", "Idle_Loop");
    bad("/clips/0/bidirectional", true);
    bad("/clips/1/bidirectional", "yes");
    bad("/clips/1/events", Json::array({{{"name", "step"}, {"phase", 1}}}));
    bad("/clips/1/events", Json::array({{{"name", "step"}, {"phase", .2}, {"reversePhase", .3}}}));
    bad("/settings/minEventWeight", 1.01);
    bad("/settings/interval", -1);
    bad("/weights/poseVelocity", -1);
    const auto idle = match.step(c, mesh, {}, .025);
    check(idle.clip == "Idle_Loop" && idle.support == Vec2(1, 0) && idle.changed && idle.decision.reason == "initial" &&
              !AnimationGraph3D::inspect(mesh),
          "motion matching owns the base pose independently from a graph");
    MotionQuery3D walk;
    walk.velocity = {0, 1};
    const auto step = match.step(c, mesh, walk, .1);
    check(step.clip == "Walk" && step.from == "Idle_Loop" && step.fadeWeight == .5f && step.support == Vec2(.5f, .5f) &&
              step.decision.continuing && step.decision.selected.total() < step.decision.continuing->total() &&
              step.rootDelta == Vec3(0, 0, .1f),
          "only the incoming clip owns travel, supports blend with the pose");
    Mesh copy = mesh;
    auto& layer = mesh.layers.emplace_back();
    layer.root = "spine_01";
    layer.animation = "Punch_Jab";
    layer.weight = .5f;
    layer.time = .2f;
    const auto observe = [&] { return Vec3(c.socket("a", "hand_r")[3]); };
    const auto hand = observe();
    MotionQuery3D jog;
    jog.velocity = {0, 5};
    const auto switchTo = match.step(c, mesh, jog, .0001);
    check(switchTo.clip == "Jog" && switchTo.from == "Walk" && glm::distance(hand, observe()) < .001f &&
              MotionMatching3D::inspect(copy)->clip == "Walk" && mesh.layers.size() == 1,
          "an interrupted match captures the live blended pose once and preserves checkpoints and layers");
    const auto held = match.step(c, mesh, walk, .01);
    check(!held.searched && !held.changed && held.decision.row == switchTo.decision.row && held.time > switchTo.time,
          "queries are throttled independently of playback, last search evidence is retained");
    c.frozen = true;
    const auto frozen = match.step(c, mesh, walk);
    c.frozen = false;
    check(!frozen.searched && !frozen.changed && frozen.time == held.time && frozen.rootDelta == Vec3(0),
          "frozen matching does not replay motion");
    auto invalid = jog;
    invalid.velocity.x = std::numeric_limits<float>::quiet_NaN();
    rejects([&] { match.step(c, mesh, invalid); }, "motion matching rejects nonfinite input");
    rejects([&] { match.step(c, mesh, jog, -.1); }, "motion matching rejects negative seconds");
    check(MotionMatching3D::inspect(mesh)->time == held.time, "invalid input cannot advance motion");
    MotionMatching3D::reset(mesh);
    jog.pose.emplace()[0].position.x = .5f;
    const auto observed = match.step(c, mesh, jog, 0);
    check(observed.clip == "Jog" && std::abs(observed.phase - .5) < .03 && observed.decision.observed,
          "fresh measured pose selects a nonzero phase");
    match.step(c, mesh, jog, .1);
    const auto still = match.step(c, mesh, {}, .1);
    check(still.clip == "Idle_Loop" && still.rootDelta == Vec3(0), "controller stop settles the moving cycle");
    const AnimationGraph3D graph(c, mesh.model,
                                 Json::parse(R"({"initial":"jump","states":{"jump":{"clip":"Jump_Loop"}}})"));
    graph.step(c, mesh, Json::object());
    MotionMatching3D::reset(mesh);
    check(!MotionMatching3D::inspect(mesh) && AnimationGraph3D::inspect(mesh)->state == "jump",
          "a state graph can take over a previously matched actor");
    mesh = initial;
    auto transit = index;
    transit["clips"][3]["next"] = "Jog";
    transit["clips"][3]["events"] = Json::array({{{"name", "finish"}, {"phase", 1.}}});
    transit["clips"][2]["events"] =
        Json::array({{{"name", "enter"}, {"phase", .025 / transit["clips"][2]["duration"].get<double>()}}});
    transit["settings"]["minEventWeight"] = 0;
    const MotionMatching3D oneShot(c, mesh.model, transit);
    MotionQuery3D sprint;
    sprint.velocity = {0, 9};
    for (int i = 0; i < 3; ++i)
        check(oneShot.step(c, mesh, sprint, .2).clip == "Sprint", "one-shot plays until its final interval");
    const auto tail = oneShot.step(c, mesh, sprint, .1);
    const auto untilEnd = transit["clips"][3]["duration"].get<double>() - .6;
    check(tail.events.size() == 2 && tail.events[0].name == "finish" && tail.events[1].name == "enter" &&
              std::abs(tail.events[0].fraction - untilEnd / .1) < 1.e-5 &&
              std::abs(tail.events[1].fraction - (untilEnd + .025 / 1.5) / .1) < 1.e-5,
          "one-shot exit and successor markers share the entire step clock");
    check(tail.clip == "Jog" && tail.decision.reason == "next" && tail.time > 0 &&
              std::abs(tail.rootDelta.z - .85f) < 1.e-4f,
          "one-shot carries fractional time and root travel to its successor without selecting itself again");
    mesh = initial;
    const auto other = *c.world.get("b").mesh;
    matchScriptTests(c, root, index);
    *c.world.get("b").mesh = other;
    mesh = initial;
}
