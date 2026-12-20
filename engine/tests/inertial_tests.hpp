#pragma once

void inertialEdgeTests(Context& c, Json data) {
    using namespace animation;
    LocalPose prior, now;
    prior.nodes.resize(2);
    now.nodes.resize(2);
    prior.nodes[0].rotation = -now.nodes[0].rotation;
    now.nodes[1].rotation = glm::angleAxis(2.9f, Vec3(0, 1, 0));
    now.nodes[1].translation = {0, 3, 4};
    now.nodes[1].scale = Vec3(.75f);
    prior.morphs = {0, .8f, .8f, -1};
    now.morphs = {.9f, .1f, .7f, -2};
    PoseDrift drift;
    drift.measure(prior, now, .01);
    auto end = now;
    drift.apply(end, 1);
    check(end.nodes[0].rotation == now.nodes[0].rotation && end.nodes[1].scale == now.nodes[1].scale &&
              glm::length(end.nodes[1].translation - now.nodes[1].translation) < .09001f &&
              glm::dot(end.nodes[1].rotation, now.nodes[1].rotation) > .9902f,
          "inertial extrapolation follows the short arc and bounds discontinuous tracks");
    check(end.morphs[0] == 1 && end.morphs[1] == 0 && std::abs(end.morphs[2] - .6f) < 1.e-5f && end.morphs[3] == -3,
          "unit shape weights are bounded, authored non-unit ranges survive");
    prior.nodes.clear();
    rejects([&] { drift.measure(prior, now, .01); }, "inertial layout mismatch");

    auto& first = c.world.create("inertia").mesh.emplace();
    first.model = first.lodModel = "assets/models/actor.glb";
    data["transitions"][0]["blend"] = "inertial";
    data["transitions"][1]["blend"] = "inertial";
    AnimationGraph3D graph(c, first.model, data);
    const Json air{{"grounded", false}}, walk{{"travel", .07}};
    auto fresh = graph.step(c, first, air);
    check(fresh.lastTransition->inertial && first.graph->transition->capture->drift.bones.empty(),
          "immediate entry uses an exact initial sample without invented velocity");
    AnimationGraph3D::reset(first);
    graph.step(c, first, walk, .02);
    graph.step(c, first, walk, .03);
    graph.step(c, first, air, .01);
    check(first.graph->transition->capture->drift.bones.size() > 60 &&
              first.graph->transition->capture->lodDrift.bones.size() ==
                  first.graph->transition->capture->drift.bones.size(),
          "independent LOD histories cover the skeleton");
    auto& other = c.world.create("rewind").mesh.emplace(first);
    auto& actor = *c.world.get("inertia").mesh;
    const auto source = c.socket("inertia", "hand_r");
    graph.step(c, actor, walk, 0);
    rejects([&] { graph.step(c, actor, {{"travel", -1}}, .01); }, "failed interrupt leaves inertial history intact");
    check(c.socket("inertia", "hand_r") == source, "paused and failed steps keep the same source");
    const auto landed = graph.step(c, actor, walk, .012);
    check(landed.lastTransition->interrupted && landed.lastTransition->inertial &&
              actor.graph->history != other.graph->history && c.socket("rewind", "hand_r") == source,
          "each side of an interrupted checkpoint owns its next history");
    graph.step(c, other, walk, .012);
    check(c.socket("inertia", "hand_r") == c.socket("rewind", "hand_r"), "rewind reproduces joint velocity exactly");
    graph.step(c, actor, walk, .23);
    graph.step(c, actor, walk);
    check(!actor.graph->transition && !actor.graph->history->transition, "expired captures leave no history chain");
    c.world.destroy("rewind");
    c.world.destroy("inertia");
}

// Reproducible stress sequence on the CC0 actor. The first three attacks
// interrupt one another, even when the sampling interval is 50 ms.
void inertialReplay(Context& c, const fs::path& root) {
    auto data = Json::parse(R"({
    "inputs":{"mode":0,"speed":0,"travel":0},
    "initial":"move",
    "states":{
       "move":{"motion":"assets/gait.motion.json","speed":"speed","distance":"travel"},
       "jab":{"clip":"Punch_Jab","loop":false},
       "swing":{"clip":"Sword_Attack","loop":false},
       "air":{"clip":"Jump_Loop"}
    },
    "transitions":[
        {"name":"resume","from":"*","to":"move","when":{"mode":0},"entry":"resume","fade":0.18},
        {"name":"punch","from":"*","to":"jab","when":{"mode":1},"fade":0.18},
        {"name":"sword","from":"*","to":"swing","when":{"mode":2},"fade":0.18},
        {"name":"airborne","from":"*","to":"air","when":{"mode":3},"fade":0.11}
    ]
 })");
    auto& actor = c.world.create("cuts");
    const std::string model = "assets/models/actor.glb";
    auto& mesh = actor.mesh.emplace();
    const auto run = [&] {
        AnimationGraph3D graph(c, model, data);
        std::vector<double> jump, slide, contact, height;
        float minimum = 1;
        double peak = 0;
        constexpr float walk = .98172f, jog = 5.862572f, sprint = 8.830779f;
        enum Mode { Move, Jab, Swing, Air };
        struct Key {
            double at;
            Mode mode;
            float speed;
        };
        constexpr Key inputs[][5] = {
            {{-2, Move, 0}, {0, Jab, 0}, {.066, Swing, 0}, {.133, Jab, 0}, {.20, Move, 0}},
            {{-2, Move, jog}, {0, Air, jog}, {.066, Move, jog}, {.133, Air, jog}, {.20, Move, jog}},
            {{-2, Move, walk}, {0, Air, walk}, {.083, Move, walk}, {.166, Jab, walk}, {.25, Move, walk}},
            {{-2, Move, jog}, {0, Air, sprint}, {.08, Move, sprint}, {.16, Air, walk}, {.24, Move, walk}},
            {{-2, Move, sprint}, {0, Jab, 0}, {.08, Move, 0}, {.21, Swing, 0}, {.32, Move, 0}},
            {{-2, Move, jog}, {0, Jab, jog}, {.10, Move, jog}, {.24, Swing, jog}, {.36, Move, jog}}};
        const auto simulate = [&](int hz, int seed, const auto& sequence) {
            const double dt = 1. / hz;
            mesh = Mesh{};
            mesh.model = model;
            Footing3D fit;
            auto legs = actorLegs();
            FootingTuning3D tuning;
            tuning.maxDrop = .09f;
            tuning.maxLift = .26f;
            tuning.maxShift = .11f;
            tuning.lockSpeed *= 60.f / hz;
            tuning.dropSpeed *= 60.f / hz;
            using Points = std::array<glm::dvec3, 12>;
            Points old{}, older{};
            std::array<bool, 2> held{};
            float world = 0;
            for (int tick = -int(hz * (.3 + 1.2 * seed / 11.)); tick <= int(.72 * hz); ++tick) {
                const double t = tick * dt + 1.e-6;
                auto input = sequence[0];
                for (const auto& next : sequence)
                    if (next.at <= t)
                        input = next;
                const auto speed = input.speed;
                auto frame =
                    graph.step(c, mesh, {{"mode", int(input.mode)}, {"speed", speed}, {"travel", speed * dt}}, dt);
                world += float(speed * dt);
                actor.position = {0, 0, world};
                mesh.constraints.clear();
                std::array<bool, 2> support{};
                if (frame.state == "air")
                    fit = Footing3D{};
                else {
                    std::array<FootPose3D, 2> raw;
                    const bool moving = frame.state == "move" && speed >= .24f;
                    const auto width = speed < 2 ? .4f : .13f;
                    for (int i = 0; i < 2; ++i) {
                        const auto phase = std::fmod(frame.phase + .5 * i, 1.);
                        support[i] = moving && phase < (speed < 2 ? .36 : .105);
                        legs[i].plant =
                            moving ? frame.fadeWeight * (1 - glm::smoothstep(width, width + .055f, float(phase))) : 0;
                        raw[i] = legs[i].sample(c, "cuts");
                    }
                    fit.solve(c.world.matrix("cuts"), raw, [](Vec2) { return 0.f; }, tuning);
                    actor.position.y -= fit.drop;
                    mesh.constraints = fit.constraints;
                }
                Points now;
                for (int i = 0; i < 2; ++i) {
                    auto foot = legs[i].sample(c, "cuts");
                    if (tick >= 0 && frame.state != "air")
                        minimum = std::min({minimum, foot.heel.y, foot.ball.y, foot.tip.y});
                    now[i] = foot.ball;
                }
                int index = 2;
                for (auto key : {"foot_l", "foot_r", "calf_l", "calf_r", "hand_l", "hand_r", "lowerarm_l", "lowerarm_r",
                                 "Head", "pelvis"})
                    now[index++] = Vec3(c.socket("cuts", key)[3]);
                for (auto& point : now)
                    point.z -= world;
                if (tick >= 0 && frame.entered && frame.lastTransition && frame.lastTransition->interrupted) {
                    double sum = 0;
                    for (size_t i = 0; i < now.size(); ++i) {
                        double change = glm::length((now[i] - old[i]) / dt - (old[i] - older[i]) / dt);
                        sum += change * change;
                        peak = std::max(peak, change);
                    }
                    jump.push_back(std::sqrt(sum / now.size()));
                }
                for (int i = 0; i < 2; ++i)
                    if (tick >= 0 && held[i] && support[i]) {
                        auto v = (now[i] - old[i]) / dt;
                        slide.push_back(std::hypot(v.x, v.z + speed));
                        height.push_back(now[i].y);
                        if (old[i].y < .026 && now[i].y < .026)
                            contact.push_back(slide.back());
                    }
                held = support;
                older = old;
                old = now;
            }
        };
        for (int hz : {20, 30, 60, 120})
            for (int seed = 0; seed < 12; ++seed)
                for (const auto& sequence : inputs)
                    simulate(hz, seed, sequence);

        const auto stats = [](std::vector<double>& samples) {
            check(!samples.empty(), "motion study produced samples");
            std::sort(samples.begin(), samples.end());
            const auto q = [&](double p) {
                const double index = p * (samples.size() - 1);
                return glm::mix(samples[size_t(index)], samples[size_t(std::ceil(index))], index - std::floor(index));
            };
            double sum = 0;
            for (auto x : samples)
                sum += x;
            return Json{{"count", samples.size()},
                        {"mean", sum / samples.size()},
                        {"median", q(.5)},
                        {"p95", q(.95)},
                        {"max", samples.back()}};
        };
        check(jump.size() == 864 && minimum > -.0002f, "all cuts executed; constrained soles stay above the floor");
        return Json{{"jump", stats(jump)},     {"peak", peak},
                    {"support", stats(slide)}, {"contact", stats(contact)},
                    {"height", stats(height)}, {"minimum", minimum}};
    };
    const auto base = run();
    for (auto& edge : data["transitions"])
        if (edge["name"] != "resume")
            edge["blend"] = "inertial";
    const auto mixed = run();
    data["transitions"][0]["blend"] = "inertial";
    const auto full = run();
    c.world.destroy("cuts");
    writeJsonFile(root / "inertia.json", Json{{"crossfade", base}, {"mixed", mixed}, {"inertial", full}});
    for (const auto* sample : {&mixed, &full})
        check((*sample)["jump"]["median"] < base["jump"]["median"] && (*sample)["peak"] < base["peak"],
              "inertial edges reduce joint velocity discontinuity across interrupted poses");
    check(mixed["support"]["count"] == base["support"]["count"] && mixed["support"]["p95"] < base["support"]["p95"] &&
              mixed["contact"]["count"] >= base["contact"]["count"] &&
              mixed["contact"]["p95"] < base["contact"]["p95"] && mixed["height"]["p95"] <= base["height"]["p95"],
          "crossfade to gait retains support and reduces foot sliding");
}
