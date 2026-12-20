#pragma once

void approachTests(Context& c) {
    const ContactEnd3D grip{"press", "hand_l", "middle_01_l", {.004f, -.012f, .005f}};
    auto& actor = c.world.create(grip.actor);
    auto& mesh = actor.mesh.emplace();
    mesh.model = "assets/models/actor.glb";
    auto profile = Json::parse(R"({
        "loop":false,"sync":[0,0.44],"clips":[{"clip":"Interact","sync":[0,0.36666666666666664]}],
        "events":[{"name":"press","phase":0.44},{"name":"press","phase":0.65,"minSpeed":1}]
    })");
    AnimationPlayer3D player(c, mesh.model, profile);
    Mesh preview;
    preview.model = mesh.model;
    const auto frame = player.seekEvent(preview, "press");
    check(std::abs(preview.time - 22.f / 30) < 1.e-6 && frame.events.empty() && frame.phase == .44,
          "event preview respects the clip remap and does not fire gameplay markers");
    rejects([&] { player.seekEvent(preview, "press", 1); }, "ambiguous active contact markers need distinct names");
    rejects([&] { player.seekEvent(preview, "unknown"); }, "missing markers are not guessed");

    const Vec3 from(1.5f, .16f, -2.f);
    const auto socket = [&] { return Vec3(c.socket(grip.actor, grip.point) * Vec4(grip.offset, 1)); };
    for (float size : {.74f, 1.f, 1.18f}) {
        actor.scale = Vec3(size);
        actor.position = from;
        actor.rotation.y = -110;
        mesh = preview;
        const Vec3 button(-1.1f, socket().y, 1.2f);
        mesh.play("Idle_Loop");
        const auto unchanged = socket();
        ContactApproach3D plan;
        plan.step(c, {grip, &preview}, button);
        check(mesh.animation == "Idle_Loop" && socket() == unchanged && actor.position == from &&
                  actor.rotation.y == -110 && mesh.constraints.empty(),
              "preview sampling leaves the live pose, transform and sockets untouched");
        check(plan.initialGap > 1.f && !plan.limited && plan.shortfall == 0 &&
                  glm::distance(from, plan.position) >= glm::distance(from, plan.nearest) && plan.turn > 0,
              "approach turns the authored grip, choosing natural and minimum-travel stances separately");
        actor.rotation.y = plan.yaw;
        actor.position = plan.position;
        mesh = preview;
        check(glm::distance(socket(), button) < .00001f && plan.correction < .00001f,
              "natural stance hits a level target with no IK");

        actor.position = plan.nearest;
        check(std::abs(glm::distance(socket(), button) - plan.nearestCorrection) < .00001f,
              "nearest stance reports the change it will require from the authored pose");
        ContactApproach3D verify;
        verify.step(c, {grip}, button, {.yaw = plan.yaw});
        check(verify.initialGap < .00001f && glm::distance(verify.nearest, plan.nearest) < .00001f,
              "closest feasible position needs no further approach");
        actor.position += glm::normalize(from - actor.position) * .002f;
        verify.step(c, {grip}, button, {.yaw = plan.yaw});
        check(verify.initialGap > .001f, "a shorter straight approach would leave the button out of reach");
        actor.position = from;
        const Vec3 high = button + Vec3(0, 3, 0);
        plan.step(c, {grip}, high, {.yaw = 90.f, .height = .31f, .reserve = .035f});
        check(plan.limited && plan.shortfall > 1 && plan.position.y == .31f && plan.yaw == 90.f,
              "a height deficit survives all horizontal adjustments");
        actor.position = plan.position;
        actor.rotation.y = plan.yaw;
        verify.step(c, {grip}, high);
        check(std::abs(verify.initialGap + .035f - plan.shortfall) < .00001f,
              "shortfall includes the requested reach reserve");
    }
    ContactApproach3D plan;
    rejects([&] { plan.step(c, {grip}, ContactSample3D{grip}); }, "approach cannot target the same actor");
    rejects([&] { plan.step(c, {grip}, from, {.reserve = 100.f}); }, "approach rejects excessive extension reserve");
    preview.model = "assets/models/other.glb";
    rejects([&] { plan.step(c, {grip, &preview}, from); }, "detached poses cannot silently target another skeleton");
    c.world.destroy(grip.actor);
}

void contactPairTests(Context& c) {
    const ContactEnd3D give{"giver", "hand_r", "middle_01_r", {.005f, .012f, -.003f}};
    const ContactEnd3D take{"taker", "hand_l", "middle_01_l", {.003f, .006f, .002f}, {}, "upperarm_l", "lowerarm_l"};
    c.world.create(give.actor);
    c.world.create(take.actor);
    auto& a = c.world.get(give.actor);
    auto& b = c.world.get(take.actor);
    auto& first = a.mesh.emplace();
    auto& second = b.mesh.emplace();
    first.model = second.model = "assets/models/actor.glb";
    first.play("Counter_Give", false);
    first.time = 2.3f;
    second.play("Interact", false);
    second.time = 22.f / 30;
    b.rotation.y = 180;
    const auto grip = [&](const ContactEnd3D& e) { return Vec3(c.socket(e.actor, e.point) * Vec4(e.offset, 1)); };
    const auto leftFoot = [&] { return Vec3(c.socket(give.actor, "ball_l")[3]); };
    const auto rightFoot = [&] { return Vec3(c.socket(take.actor, "ball_r")[3]); };
    const auto floorA = leftFoot();
    ContactPairTuning3D t;
    t.span = {.01f, -.015f, .16f};
    ContactPair3D fit;
    for (float scale : {.82f, 1.f, 1.13f}) {
        b.scale = Vec3(scale);
        for (float ground : {-.22f, 0.f, .18f}) {
            for (float distance : {.55f, 1.26f, 1.51f, 2.5f}) {
                b.position = {-.16f, ground, distance};
                const auto floorB = rightFoot();
                const auto start = grip(take) - grip(give);
                for (int side : {0, 1, 2, 3}) {
                    t.bias = side / 3.f;
                    t.softness = side == 2 ? .2f : 0;
                    t.center = side == 3 ? std::optional<Vec3>({2.f, 2.7f, .5f}) : std::nullopt;
                    fit.step(c, give, take, t);
                    check(fit.second.root == take.root && fit.second.joint == take.joint,
                          "pair keeps the second actor's explicit pivots");
                    check(first.constraints.empty() && second.constraints.empty() &&
                              std::abs(fit.initialGap - glm::length(start - t.span)) < .00001f,
                          "pair previews the authored span without applying its corrections");
                    if (distance == 2.5f)
                        check(fit.limited && fit.gap > .5f, "separated interactors cannot exchange an item");
                    if (distance == .55f)
                        check(!fit.limited && fit.gap == 0, "overlapping shells admit a shared grip");
                    if (!side) {
                        ContactApproach3D plan;
                        plan.step(c, {give}, ContactSample3D{take}, {.yaw = 0.f, .span = t.span});
                        check(std::abs(plan.initialGap - fit.gap) < .00001f && !plan.limited,
                              "two-actor approach reproduces the full solver's reach deficit");
                        const auto before = a.position;
                        a.position = plan.position;
                        ContactPair3D arrived;
                        arrived.step(c, give, take, t);
                        check(!arrived.limited && std::abs(plan.correction - arrived.initialGap) < .00001f,
                              "moving just the first actor to its stance admits a grip across a step");
                        a.position = before;
                    }
                    auto swapped = t;
                    swapped.bias = 1 - t.bias;
                    swapped.span = -t.span;
                    ContactPair3D reversed;
                    reversed.step(c, take, give, swapped);
                    check(glm::distance(fit.center, reversed.center) < .00001f &&
                              std::abs(fit.gap - reversed.gap) < .00001f,
                          "swapping grips, bias and span preserves the world handoff");
                    first.constraints.push_back(fit.first);
                    second.constraints.push_back(fit.second);
                    const auto p = grip(give), q = grip(take);
                    check(std::abs(glm::length(q - p - t.span) - fit.gap) < .00003f &&
                              glm::distance(.5f * (p + q), fit.center) < .00003f,
                          "full-weight solved sockets agree with preview for two different actor scales");
                    check(leftFoot() == floorA && rightFoot() == floorB, "arms do not displace supporting feet");
                    first.constraints.clear();
                    second.constraints.clear();
                }
            }
        }
    }
    b.scale = Vec3(1);
    b.position = {-.16f, .05f, 1.34f};
    t.center.reset();
    t.weight = 0;
    fit.step(c, give, take, t);
    check(fit.first.weight == 0 && fit.second.weight == 0 && !fit.limited, "pair release leaves a valid preview");
    rejects([&] { fit.step(c, give, give); }, "pair needs separate actors");
    rejects([&] { fit.step(c, give, {take.actor, take.node, "hand_r"}); }, "pair validates descendant scope");
    rejects([&] { fit.step(c, give, take, {.bias = 1.1f}); }, "pair rejects an invalid grip bias");
    rejects([&] { fit.step(c, give, take, {.softness = -.1f}); }, "pair rejects a negative soft zone");
    b.scale.x = .7f;
    rejects([&] { fit.step(c, give, take); }, "pair does not assume spheres under anisotropic scale");
    c.world.destroy(take.actor);
    c.world.destroy(give.actor);
}

void contactFitTests(Context& c, const fs::path& root) {
    approachTests(c);
    contactPairTests(c);
    const std::string id = "grip";
    auto& actor = c.world.create(id);
    auto& mesh = actor.mesh.emplace();
    mesh.model = "assets/models/actor.glb";
    mesh.play("Sword_Attack", false);
    mesh.time = .27f;
    const auto socket = [&](const std::string& name, Vec3 offset = Vec3(0)) {
        return Vec3(c.socket(id, name) * Vec4(offset, 1));
    };
    ContactFit3D fit;
    actor.position = {2.3f, -.12f, 4.f};
    actor.rotation = {15, 88, -9};
    const Vec3 wanted(.04f, .06f, -.023f), tip(.003f, .013f, -.005f);
    for (float mirror : {1.f, -1.f}) {
        actor.scale = {.75f * mirror, 1.3f, 1.4f};
        const auto before = actor.position;
        std::array<ContactTarget3D, 2> hands{{{"hand_r", socket("middle_01_r", tip) + wanted, "middle_01_r", tip},
                                              {"hand_l", socket("hand_l") + wanted}}};
        fit.step(c, id, hands);
        check(actor.position == before && mesh.constraints.empty() && !fit.limited &&
                  glm::distance(fit.shift, wanted) < .00001f && fit.gaps.size() == 2 && fit.constraints.size() == 2,
              "coincident grip displacements translate the visual without mutating body or pose");
        actor.position += fit.shift;
        mesh.constraints = fit.constraints;
        check(glm::distance(socket("middle_01_r", tip), hands[0].target) < .00002f &&
                  glm::distance(socket("hand_l"), hands[1].target) < .00002f,
              "animated finger and wrist targets stay in world space through non-uniform and mirrored transforms");
        actor.position = before;
        mesh.constraints.clear();
        for (auto& hand : hands)
            hand.weight = .5f;
        fit.step(c, id, hands);
        check(glm::distance(fit.shift, wanted * .5f) < .00001f,
              "blending two partial grips fades their shared shift once");
        for (auto& hand : hands)
            hand.drive = 0;
        fit.step(c, id, hands);
        check(fit.shift == Vec3(0) && fit.constraints.back().weight == .5f,
              "isolating the hands keeps the body fixed but still allows a reach");
    }
    actor.position = actor.rotation = Vec3(0);
    actor.scale = Vec3(1);
    mesh.play("Idle_Loop");
    const auto right = socket("hand_r"), left = socket("hand_l");
    ContactTarget3D grab{"hand_r", right + wanted};
    for (const auto hz : {20, 30, 60, 120}) {
        fit = {};
        const ContactTuning3D speed{.1f, .2f / hz};
        for (int n = 0; n < hz; ++n) {
            const auto before = fit.shift;
            if (n < hz / 2)
                fit.step(c, id, std::array{grab}, speed);
            else
                fit.step(c, id, {}, speed);
            check(glm::distance(before, fit.shift) <= *speed.maxStep + 1.e-6f,
                  "visual speed is bounded on grip and release");
            if (n == hz / 2 - 1)
                check(glm::distance(fit.shift, wanted) < 1.e-5f, "steady grips converge in world units");
        }
        check(glm::length(fit.shift) < 1.e-6f && fit.constraints.empty() && fit.gaps.empty(),
              "empty targets release the visual and all slots");
    }
    const auto away = glm::normalize(right - socket("upperarm_r"));
    const auto arm =
        glm::distance(socket("upperarm_r"), socket("lowerarm_r")) + glm::distance(socket("lowerarm_r"), right);
    const auto across = socket("upperarm_l") + .35f * (socket("upperarm_l") - left);
    const auto extended = socket("upperarm_r") + away * (arm + .06f);
    fit.step(c, id, std::array{ContactTarget3D{"hand_r", extended}, ContactTarget3D{"hand_l", across}});
    check(fit.limited && glm::length(fit.shift) < .12001f && fit.gaps[0] < .0001f && fit.gaps[1] < .0001f,
          "the fit can travel along the budget boundary to satisfy a fully extended arm");
    const auto far = right + away * .8f;
    ContactTarget3D distant{"hand_r", far};
    fit.step(c, id, std::array{distant}, {.1f});
    check(fit.limited && std::abs(glm::length(fit.shift) - .1f) < 1.e-6f && fit.gaps[0] > .3f,
          "unreachable target reports the remaining distance after the shift budget");
    actor.position = fit.shift;
    mesh.constraints = fit.constraints;
    check(std::abs(glm::distance(socket("hand_r"), far) - fit.gaps[0]) < .00002f,
          "gap agrees with the solved socket after consuming the visual shift");
    actor.position = Vec3(0);
    mesh.constraints.clear();
    ContactTarget3D other{"hand_l", left - away * .8f};
    fit.step(c, id, std::array{distant, other});
    const auto prior = fit;
    fit.step(c, id, std::array{other, distant});
    check(fit.limited && glm::length(fit.shift) < .12001f && glm::distance(prior.shift, fit.shift) < .00001f &&
              std::abs(prior.gaps[1] - fit.gaps[0]) < .00001f && std::abs(prior.gaps[0] - fit.gaps[1]) < .00001f,
          "competing grips retain their diagnostics when submitted in reverse order");

    rejects([&] { fit.step(c, id, std::array{grab, grab}); }, "contactFit rejects overlapping reaches");
    rejects([&] { fit.step(c, id, std::array{grab, ContactTarget3D{"middle_01_r", right}}); },
            "contactFit rejects a finger chain nested in a wrist reach");
    rejects([&] { fit.step(c, id, std::array{ContactTarget3D{"hand_l", right, "middle_01_r"}}); },
            "contactFit rejects a point outside its limb");
    rejects([&] { fit.step(c, id, std::array{ContactTarget3D{"root", left}}); }, "contactFit needs two proximal bones");
    rejects([&] { fit.step(c, id, std::array<ContactTarget3D, 5>{}); }, "bounded contact count");
    rejects([&] { fit.step(c, id, std::array{grab}, {.12f, -1.f}); }, "negative contact step");
    grab.drive = std::numeric_limits<float>::infinity();
    rejects([&] { fit.step(c, id, std::array{grab}); }, "finite contact weights");
    actor.scale.x = 0;
    rejects([&] { fit.step(c, id, {}); }, "contactFit needs an invertible model matrix");
    actor.scale.x = 1;
    constexpr auto file = "assets/scripts/contact.lua";
    const std::string source = R"lua(
      return {update=function(c)
        local p=c.socket("grip","middle_01_r").position
        p[2]=p[2]+.08
        local a=c.contactFit3D("grip",{{root="upperarm_r",joint="lowerarm_r",node="hand_r",point="middle_01_r",target=p}})
        assert(a.constraints[1].root=="upperarm_r" and a.constraints[1].joint=="lowerarm_r")
        assert(#a.constraints==1 and not a.limited and a.gaps[1]<.00001 and math.abs(a.shift[2]-.08)<.00001)
        c.set("grip",{position=a.shift})
        c.constraint3D("grip",1,a.constraints[1])
        assert(math.abs(c.socket("grip","middle_01_r").position[2]-p[2])<.00002)
        c.constraint3D("grip",1,false)
        c.set("grip",{position={0,0,0}})
        local b=c.contactFit3D("grip",{},{shift=a.shift,maxStep=.02})
        assert(#b.constraints==0 and #b.gaps==0 and b.limited and math.abs(b.shift[2]-.06)<.00001)
      end}
    )lua";
    writeBytes(root / file, Bytes(source.begin(), source.end()));
    Assets assets({root});
    Script script(assets, file);
    script.call("update", c);
    check(mesh.constraints.empty() && actor.position == Vec3(0), "Lua contact fit returns reusable reach rules");
    c.world.destroy(id);
}
