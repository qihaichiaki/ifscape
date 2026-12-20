#pragma once

void reactionTests(Context& c, const fs::path& root) {
    using Chain = std::array<ReactionLink3D, 4>;
    const Chain links{{{"spine_01", 1.45f, 2.6f, 12},
                       {"spine_02", 1.1f, 3.2f, 10},
                       {"spine_03", .8f, 3.7f, 9},
                       {"neck_01", .32f, 4.2f, 8}}};
    const std::string id = "react";
    auto& actor = c.world.create(id);
    auto& mesh = actor.mesh.emplace();
    mesh.model = "assets/models/actor.glb";
    mesh.play("Idle_Loop");
    const auto point = [&](const char* name) { return c.world.localPoint(id, Vec3(c.socket(id, name)[3])); };
    const auto hit = [&](float x = 0, float y = 1.63f) {
        return ReactionHit3D{c.world.worldPoint(id, {x, y, .12f}), glm::mat3(c.world.matrix(id)) * Vec3(0, 0, -18)};
    };
    const auto displacement = [&](float x, float height) {
        Reaction3D reaction;
        mesh.constraints.clear();
        auto start = point("Head");
        reaction.step(c, id, links, std::array{hit(x, height)}, .05);
        mesh.constraints = reaction.constraints;
        return point("Head") - start;
    };
    const auto low = displacement(0, 1.10f), torso = displacement(0, 1.33f), high = displacement(0, 1.63f);
    check(low.z < 0 && low.z > torso.z && torso.z > high.z && high.z < -.13f,
          "higher impacts progressively engage the torso without counter-rotating the neck");
    const auto offset = displacement(.24f, 1.63f);
    actor.position = {4, 1, -3};
    actor.rotation.y = 89;
    for (float scale : {1.f, -1.f}) {
        actor.scale.x = scale;
        check(glm::distance(offset, displacement(.24f, 1.63f)) < .00002f,
              "world torque follows rotated and mirrored actors");
    }
    actor.position = actor.rotation = Vec3(0);
    actor.scale = Vec3(1);
    mesh.constraints.clear();
    const auto start = point("Head");
    for (auto push : {Vec3(18, 0, 0), Vec3(-18, 0, 0), Vec3(0, 0, 18), Vec3(0, 0, -18)}) {
        Reaction3D reaction;
        reaction.step(c, id, links, std::array{ReactionHit3D{start, push}}, .05);
        mesh.constraints = reaction.constraints;
        check(glm::dot(point("Head") - start, push) > 1.5f, "each cardinal impact deflects the head along the push");
        mesh.constraints.clear();
    }
    auto numeric = links;
    numeric.front().node = "#52";
    Reaction3D selected;
    selected.step(c, id, numeric, std::array{hit()}, .05);
    mesh.constraints = selected.constraints;
    check(glm::distance(point("Head") - start, high) < .00001f,
          "numeric socket and rotation selectors resolve the same node");
    mesh.constraints.clear();
    numeric[1].node = "spine_01";
    rejects([&] { Reaction3D{}.step(c, id, numeric, std::array{hit()}); },
            "aliasing two links to one joint is invalid");
    std::array<Vec3, 10> reference;
    for (int fps : {20, 30, 60, 120}) {
        Reaction3D reaction;
        for (int tick = 1; tick <= fps; ++tick) {
            mesh.constraints.clear();
            const auto impulse = hit();
            reaction.step(c, id, links, std::span(&impulse, tick == 1 ? 1 : 0), 1. / fps);
            mesh.constraints = reaction.constraints;
            if (tick % (fps / 10) == 0) {
                auto& expected = reference[tick / (fps / 10) - 1];
                if (fps == 20)
                    expected = point("Head");
                check(glm::distance(expected, point("Head")) < .00002f, "same time, same reaction across frame rates");
            }
        }
        check(reaction.joints.empty() && mesh.constraints.empty() && start == point("Head"),
              "reaction releases all constraint slots and residual motion at rest");
    }
    Reaction3D state;
    const auto front = hit();
    state.step(c, id, links, std::array{front, ReactionHit3D{front.point, -front.impulse}});
    check(state.joints.empty() && state.constraints.empty(), "simultaneous opposing hits cancel before speed clamps");
    state.step(c, id, links, std::array{front}, 0);
    check(state.joints.size() == links.size() && state.constraints.empty(),
          "instant impulses affect velocity before angle");
    state.step(c, id, links);
    const auto before = state.joints.front();
    c.frozen = true;
    state.step(c, id, links, std::array{front});
    c.frozen = false;
    check(before.angle == state.joints.front().angle && before.velocity == state.joints.front().velocity,
          "frozen ticks neither decay nor add impulses");
    for (auto bad : {Chain{{{"hand_l"}, {"hand_r"}, {"neck_01"}, {"Head"}}},
                     Chain{{{"spine_01"}, {"spine_01"}, {"spine_02"}, {"Head"}}},
                     Chain{{{"spine_01"}, {"spine_02"}, {"spine_03"}, {"absent"}}}}) {
        rejects([&] { Reaction3D{}.step(c, id, bad, std::array{front}); },
                "reaction links must be distinct bones in one chain");
    }
    auto changed = links;
    changed.back().node = "Head";
    rejects([&] { state.step(c, id, changed); }, "changed reaction links require resetting history");
    changed = links;
    changed.front().inertia = 0;
    rejects([&] { state.step(c, id, changed); }, "reaction links need positive inertia");
    auto badHit = front;
    badHit.impulse.x = INFINITY;
    rejects([&] { state.step(c, id, links, std::array{badHit}); }, "reaction rejects non-finite hits");
    rejects([&] { state.step(c, id, links, {}, -1); }, "reaction rejects negative dt");
    check(before.angle == state.joints.front().angle && before.velocity == state.joints.front().velocity,
          "invalid reaction input leaves the previous sample intact");

    mesh.play("Jog");
    auto& layer = mesh.layers.emplace_back();
    layer.animation = "Punch_Jab";
    layer.root = "spine_01";
    layer.weight = .7f;
    layer.time = .3f;
    const auto bend = [&] {
        const auto elbow = point("lowerarm_r");
        return glm::dot(glm::normalize(point("upperarm_r") - elbow), glm::normalize(point("hand_r") - elbow));
    };
    const auto angle = bend();
    const auto foot = point("foot_l"), other = point("foot_r"), hand = point("hand_r");
    auto blow = hit(.28f);
    blow.impulse *= 1.e6f;
    for (int i = 0; i < 15; ++i) {
        mesh.constraints.clear();
        state.step(c, id, links, std::array{blow});
        mesh.constraints = state.constraints;
        for (const auto& rule : mesh.constraints) {
            const auto joint =
                std::find_if(links.begin(), links.end(), [&](const auto& link) { return link.node == rule.node; });
            check(joint != links.end() && glm::length(rule.target) <= joint->limit + .00001f,
                  "repeated off-centre impacts stay inside the authored angular envelope");
        }
        check(point("foot_l") == foot && point("foot_r") == other && std::abs(angle - bend()) < .00002f &&
                  glm::distance(hand, point("hand_r")) > .015f,
              "torso twist carries a layered punch without elbow inversion or moving either leg");
    }

    mesh.layers.clear();
    mesh.constraints.clear();
    mesh.play("Idle_Loop");
    constexpr auto file = "assets/scripts/reaction.lua";
    const std::string source = R"lua(
      return {update=function(c)
        local links={{node="spine_01"},{node="neck_01",limit=10}}
        local hit={point={0,1.7,.12},impulse={0,0,-18}}
        local a=c.reaction3D("react",links,{hits={hit}})
        assert(#a.constraints==2 and #a.joints==2 and a.joints[1].angle[1]<0)
        assert(a.constraints[1].node=="neck_01" and a.constraints[2].node=="spine_01")
        for i,rule in ipairs(a.constraints) do c.constraint3D("react",i,rule) end
        for i=#a.constraints,1,-1 do c.constraint3D("react",i,false) end
        local b=c.reaction3D("react",links,{joints=a.joints,hits={},seconds=1})
        assert(#b.constraints==0 and b.joints==nil)
        assert(c.reaction3D("react",links).joints==nil)
      end}
    )lua";
    writeBytes(root / file, Bytes(source.begin(), source.end()));
    Assets assets({root});
    Script script(assets, file);
    script.call("update", c);
    check(mesh.constraints.empty(), "Lua reaction history round trips and releases slots");
    for (const auto* options :
         {"{seconds=true}", "{hits=false}", "{hits={{impulse={1,0,0}}}}", "{joints={}}", "{extra=1}"}) {
        const auto bad =
            std::string(R"(return {update=function(c)c.reaction3D("react",{{node="Head"}},)") + options + ") end}";
        writeBytes(root / file, Bytes(bad.begin(), bad.end()));
        Assets invalidAssets({root});
        Script invalid(invalidAssets, file);
        rejects([&] { invalid.call("update", c); }, "Lua reaction options reject malformed input");
    }
    c.world.destroy(id);
}
