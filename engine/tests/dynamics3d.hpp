// Included in the core test namespace.
void dynamics3DTests() {
    const auto close = [](float a, float b) { return std::abs(a - b) < .0004f; };
    const auto root = pathFromUtf8(TEST_OUTPUT) / "dynamics";
    constexpr auto file = "assets/scripts/loads.lua";
    const std::string lua = R"lua(
return {
    start=function(c)
        c.impulse3D("crate",{1,0,0},{2,1,0})
        c.force3D("crate",{1,0,0})
        c.torque3D("crate",{0,0,-1})
        c.angularImpulse3D("crate",{0,0,.5})
        assert(c.entity("crate").angularVelocity[3]==0)
    end,
    update=function(c)
        local hits=c.contacts3D("ball")
        assert(#hits==1 and hits[1].a=="ball" and hits[1].b=="floor")
        assert(hits[1].began and hits[1].normal[2]<-.99 and hits[1].closingSpeed>2.9)
        assert(#c.contacts3D()==1 and #c.contacts3D("crate")==0)
        c.set("ball",{angularVelocity={0,0,-90}})
        assert(c.entity("ball").angularVelocity[3]==-90)
    end
}
)lua";
    writeBytes(root / file, Bytes(lua.begin(), lua.end()));
    Assets assets({root});
    Sound audio(assets);
    Context c(audio);
    auto& world = c.world;
    world.name = "Impulse";
    auto& crate = world.create("crate").body3d.emplace();
    crate.type = "dynamic";
    crate.density = 2;
    crate.gravity = false;
    crate.lockRotation = false;
    crate.localOffset = {2, 0, 0};
    Script script(assets, file);
    script.call("start", c);
    rejects([&] { world.force3D("crate", {0, std::numeric_limits<float>::infinity(), 0}); }, "reject infinite load");
    Physics physics;
    physics.sync(world);
    physics.sync(world);
    const auto step = [&] { physics.step(world, c.contacts); };
    step();
    // A 1 m cube weighing 2 kg has Izz=1/3. Its center, not its pivot, is at x=2.
    const float speed = (1 + dt) * .5f;
    const float spin = glm::degrees(-3 * (.5f + dt));
    check(close(crate.velocity.x, speed) && close(crate.angularVelocity.z, spin),
          "sum forces and impulses about center of mass at fixed dt");
    step();
    check(close(crate.velocity.x, speed) && close(crate.angularVelocity.z, spin), "consume loads once");
    crate.linearDamping = 6;
    crate.angularDamping = 2;
    step();
    check(close(crate.velocity.x, speed / (1 + 6 * dt)) && close(crate.angularVelocity.z, spin / (1 + 2 * dt)),
          "independent angular and linear damping");
    auto copy = World::fromJson(world.toJson());
    const auto& restored = *copy.get("crate").body3d;
    check(restored.angularVelocity == crate.angularVelocity && restored.linearDamping == 6 &&
              restored.angularDamping == 2,
          "save damping and world spin");
    crate.linearDamping = -1;
    rejects([&] { step(); }, "negative damping");
    crate.linearDamping = 0;
    world.impulse3D("crate", {9, 0, 0});
    world.destroy("crate");
    auto& fresh = world.create("crate").body3d.emplace();
    fresh.type = "dynamic";
    fresh.gravity = false;
    step();
    check(fresh.velocity == Vec3(0) && fresh.angularVelocity == Vec3(0), "destroy drops pending loads before ID reuse");
    rejects([&] { world.torque3D("crate", {0, 1, 0}); }, "torque on a rotation lock");
    world.impulse3D("crate", {1, 0, 0}, Vec3(0, 0, 1));
    step();
    check(close(fresh.velocity.x, 1) && fresh.angularVelocity == Vec3(0), "locked body absorbs only linear impulse");
    world.destroy("crate");
    auto& floor = world.create("floor");
    floor.position = {0, -.5f, 0};
    floor.body3d.emplace().size = {8, 1, 8};
    rejects([&] { world.force3D("floor", {1, 0, 0}); }, "no loads on a static body");
    auto& ball = world.create("ball");
    ball.position = {0, .45f, 0};
    auto& sphere = ball.body3d.emplace();
    sphere.type = "dynamic";
    sphere.shape = "sphere";
    sphere.lockRotation = false;
    sphere.velocity = {2, -3, 0};
    sphere.angularVelocity = {0, 0, glm::degrees(2.f)};
    step();
    check(c.contacts.size() == 1 && c.contacts[0].points == 1, "sphere contact");
    const auto& hit = c.contacts[0];
    check(hit.spatial && hit.began && !hit.sensor && close(hit.normal.y, -1) && close(hit.depth, .05f) &&
              close(hit.point.y, -.025f) && close(hit.closingSpeed, 3) && close(hit.slidingSpeed, 2.95f),
          "contact midpoint and pre-solve relative velocity include spin");
    script.call("update", c);
    step();
    check(c.contacts.size() == 1 && !c.contacts[0].began, "continued contact");
    floor.body3d->sensor = true;
    step();
    check(c.contacts.size() == 1 && c.contacts[0].sensor && c.contacts[0].began && c.contacts[0].points == 0 &&
              !c.contacts[0].toJson().contains("normal"),
          "triggers have no contact patch");
    World throwTest;
    throwTest.name = "Substeps";
    auto& detector = throwTest.create("detector");
    detector.position = {.6f, 0, 0};
    detector.body3d.emplace().size = {.04f, 2, 2};
    detector.body3d->sensor = true;
    auto& launch = throwTest.create("launch");
    auto& load = launch.body3d.emplace();
    load.type = "dynamic";
    load.density = 2;
    load.gravity = false;
    load.lockRotation = false;
    throwTest.solver3d.substeps = 0;
    rejects([&] { throwTest.validate(); }, "zero physical substeps");
    throwTest.solver3d.substeps = 9;
    rejects([&] { throwTest.validate(); }, "too many physical substeps");
    throwTest.solver3d.substeps = 8;
    check(World::fromJson(throwTest.toJson()).solver3d.substeps == 8, "substeps round trip");
    Physics sample;
    throwTest.impulse3D("launch", {144, 0, 0});
    throwTest.angularImpulse3D("launch", {0, 0, .5f});
    throwTest.force3D("launch", {120, 0, 0});
    throwTest.torque3D("launch", {0, 0, -10});
    sample.step(throwTest, c.contacts);
    check(close(load.velocity.x, 73) && close(load.angularVelocity.z, glm::degrees(1.f)) &&
              close(launch.position.x, (72 + 9.f / 16) * dt),
          "instant throw and continuous forces act over distinct substeps");
    check(c.contacts.size() == 1 && c.contacts[0].sensor && c.contacts[0].began, "one transient trigger per tick");
    sample.step(throwTest, c.contacts);
    check(c.contacts.empty() && close(load.velocity.x, 73), "no stale contacts or repeated substep load");
}
