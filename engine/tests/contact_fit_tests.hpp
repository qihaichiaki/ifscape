#pragma once

void contactFitTests(Context& c, const fs::path& root) {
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
        local a=c.contactFit3D("grip",{{node="hand_r",point="middle_01_r",target=p}})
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
