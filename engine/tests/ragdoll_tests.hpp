#pragma once

void ragdollTests(Context& c) {
    auto& world = c.world;
    const auto original = world.solver3d;
    world.solver3d = {12, 4, 3};
    auto& deck = world.create("deck");
    deck.position.y = -.5f;
    deck.body3d.emplace().size = {20, 1, 20};
    const std::string id = "doll";
    auto& actor = world.create(id);
    actor.rotation.y = 90;
    auto& mesh = actor.mesh.emplace();
    mesh.model = "assets/models/actor.glb";
    mesh.play("Punch_Jab", false, 0);
    const auto point = [&](const std::string& node) { return Vec3(c.socket(id, node)[3]); };
    const auto count = world.entities().size();
    const auto profile = c.readJson("assets/actor.ragdoll.json");
    Ragdoll3D doll;
    const auto reject = [&](const Json& bad) {
        rejects([&] { doll.start(c, id, bad); }, "invalid ragdoll setup rejected");
        check(!doll.active() && world.joints3D().empty() && world.entities().size() == count,
              "failed setup leaves no hidden physics bodies");
    };
    auto bad = profile;
    bad["bones"][2]["end"] = "pelvis";
    reject(bad);
    bad = profile;
    bad["bones"].push_back(profile.at("bones").back());
    reject(bad);
    bad = profile;
    bad["bones"][4]["axis"] = {0, 1, 0};
    reject(bad);
    bad = profile;
    bad["bones"].back()["radius"] = 0;
    reject(bad);
    actor.scale.x = 2;
    reject(profile);
    actor.scale.x = 1;
    auto shuffled = profile;
    std::reverse(shuffled["bones"].begin(), shuffled["bones"].end());
    const auto hand = point("hand_l");
    doll.start(c, id, shuffled);
    check(doll.owns(world) && doll.active() && doll.bodies().size() == 13 && world.joints3D().size() == 12,
          "discover nearest simulated parents independently of declaration order");
    const auto first = doll.pose(c);
    mesh.constraints = first.constraints;
    check(first.constraints.size() == 13 && glm::length(first.offset) < .00001f &&
              glm::distance(hand, point("hand_l")) < .00002f,
          "capture a bent elbow without a first-frame pose change");
    rejects([&] { doll.start(c, id, profile); }, "duplicate ragdoll activation");
    rejects([&] { doll.pose(c, 1.1f); }, "out-of-range ragdoll weight");
    Physics physics;
    std::vector<Contact> contacts;
    world.impulse3D(doll.bodies().at("spine_02"), {0, 0, 60});
    bool touched = false;
    float gap = 0, mismatch = 0;
    Vec3 landed;
    for (int tick = 0; tick < 150; ++tick) {
        actor.position = {};
        mesh.constraints.clear();
        doll.drive(c);
        physics.step(world, contacts);
        const auto frame = doll.pose(c);
        actor.position += frame.offset;
        mesh.constraints = frame.constraints;
        landed = point("pelvis");
        gap = std::max(gap, frame.separation);
        check(glm::distance(landed, frame.pivot) < .00002f && frame.speed < 12,
              "physical root and visible pelvis stay together");
        for (const auto& [name, body] : doll.bodies())
            if (name != "pelvis") {
                const auto& joint = world.joints3D().at(body);
                mismatch = std::max(mismatch, glm::distance(point(name), joint.state.worldAnchorB));
            }
        for (const auto& hit : contacts)
            touched |= hit.a == "deck" || hit.b == "deck";
    }
    check(touched && gap < .024f && mismatch < .03f && landed.y > 0 && landed.y < .45f && point("Head").y < .6f,
          "impacted limbs collide with the deck without tearing away from the skeleton");
    const auto fallenHand = point("hand_l");
    doll.release(world);
    check(doll.owns(world) && !doll.active() && world.joints3D().empty() && world.entities().size() == count,
          "freeze the pose and release all simulation proxies");
    for (const float weight : {1.f, .75f, .5f, .25f, 0.f}) {
        mesh.constraints.clear();
        actor.position = {1, 0, -1};
        const auto base = point("pelvis");
        const auto frame = doll.pose(c, weight);
        actor.position += frame.offset;
        mesh.constraints = frame.constraints;
        check(glm::distance(point("pelvis"), glm::mix(base, landed, weight)) < .00001f &&
                  (weight != 1 || glm::distance(point("hand_l"), fallenHand) < .00001f) &&
                  (weight != 0 || frame.constraints.empty()),
              "release can move the controller before fading out a frozen pose");
    }
    doll.reset(world);
    check(!doll.owns(world), "reset discards the frozen pose");
    mesh.play("Idle_Loop", true, 0);
    const auto& rows = profile.at("bones");
    const auto arm = Json{{"bones", {rows.at(4), rows.at(3)}}, {"pinned", true}, {"frequency", 3}};
    doll.start(c, id, arm);
    world.impulse3D(doll.bodies().at("lowerarm_l"), {4, 3, 7});
    float swing = 0;
    for (int tick = 0; tick < 42; ++tick) {
        actor.position.x += .015f;
        actor.rotation.y += 1;
        mesh.constraints.clear();
        const auto origin = point("pelvis"), wrist = point("hand_l");
        doll.drive(c);
        physics.step(world, contacts);
        const auto frame = doll.pose(c);
        mesh.constraints = frame.constraints;
        check(frame.offset == Vec3(0) && frame.separation < .01f && point("pelvis") == origin,
              "powered arm tracks a moving shoulder without displacing the animated lower body");
        swing = std::max(swing, glm::distance(wrist, point("hand_l")));
    }
    check(swing > .12f, "partial simulation responds to a local impact");
    const auto stale = doll.bodies().at("lowerarm_l");
    world.destroy(stale);
    world.create(stale);
    rejects([&] { doll.drive(c); }, "removed proxy cannot be silently rebound by name");
    world.destroy(id);
    doll.reset(world);
    check(world.find(stale) && world.entities().size() == count && world.joints3D().empty(),
          "owner destruction removes proxies but keeps an unrelated replacement");
    world.destroy(stale);
    world.destroy("deck");
    world.solver3d = original;
}
