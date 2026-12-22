void joint3DTests() {
    const auto root = pathFromUtf8(TEST_OUTPUT) / "joints";
    constexpr auto file = "assets/scripts/machine.lua";
    const std::string lua = R"lua(
return {
    update=function(c)
        local j=c.joint3D("turn")
        assert(j.active and j.angle>44 and j.angle<46 and j.motor.speed==90)
        local reversed=c.joint3D("turn",{motor={speed=-90}})
        assert(reversed.angle==j.angle and reversed.motor.maxForce==60)
        c.joint3D("lift",{motor={speed=-1}})
    end,
    afterPhysics=function(c)
        assert(c.joint3D("lift").translation>.24)
        c.joint3D("turn",{limits={0,30},motor={speed=90}})
        c.joint3D("lift",{limits={0,.4},motor={speed=1}})
    end,
    start=function(c)
        assert(c.joint3D("pin")==nil)
        local pin=c.joint3D("pin",{type="fixed",a="stand",b="weight",anchor={4,0,0},breakForce=5})
        assert(not pin.active and not pin.broken)
    end
}
)lua";
    writeBytes(root / file, Bytes(lua.begin(), lua.end()));
    Assets assets({root});
    Sound audio(assets);
    Context c(audio);
    Script script(assets, file);
    Physics physics;
    auto& w = c.world;
    w.name = "Workshop";
    auto& stand = w.create("stand");
    stand.body3d.emplace();
    auto make = [&](const std::string& id, float x) -> Entity& {
        auto& e = w.create(id);
        e.position = {x, 0, 0};
        auto& b = e.body3d.emplace();
        b.type = "dynamic";
        b.lockRotation = false;
        b.gravity = false;
        return e;
    };
    auto& rotor = make("rotor", 0);
    auto& carriage = make("carriage", 2);
    auto& weight = make("weight", 4);
    Joint3D hinge;
    hinge.type = "hinge";
    hinge.a = "stand";
    hinge.b = "rotor";
    hinge.axis = {0, 0, 2};
    hinge.motor = Joint3D::Motor{90, 60};
    w.setJoint3D("turn", hinge);
    auto slider = hinge;
    slider.type = "slider";
    slider.b = "carriage";
    slider.anchor = {2, 0, 0};
    slider.axis = {0, 1, 0};
    slider.motor = Joint3D::Motor{1, 150};
    w.setJoint3D("lift", slider);
    auto step = [&](int ticks = 1) {
        while (ticks-- > 0)
            physics.step(w, c.contacts);
    };
    auto joint = [&](const char* id) -> const Joint3D& { return w.joints3D().at(id); };
    auto near = [](float actual, float expected, float tolerance, const char* message) {
        const auto label =
            std::string(message) + " expected " + std::to_string(expected) + ", measured " + std::to_string(actual);
        check(std::isfinite(actual) && std::abs(actual - expected) <= tolerance, label.c_str());
    };
    const auto restored = World::fromJson(w.toJson());
    check(restored.toJson() == w.toJson(), "joint document round trip");
    rejects([&] { w.setJoint3D("repeat", hinge); }, "duplicate joint pair");
    auto bad = hinge;
    bad.axis = {0, 0, 0};
    rejects([&] { w.setJoint3D("turn", bad); }, "zero hinge axis");
    bad = hinge;
    bad.limits = Vec2(30, 90);
    rejects([&] { w.setJoint3D("turn", bad); }, "initial angle outside joint limits");
    rotor.body3d->lockRotation = true;
    rejects([&] { step(); }, "locked joint endpoint");
    rotor.body3d->lockRotation = false;
    step();
    near(carriage.body3d->velocity.y, 1, .001f, "slider speed");
    near(rotor.body3d->angularVelocity.z, 90, .02f, "hinge speed");
    near(joint("turn").state.torque.z, glm::radians(90.f) / (6 * dt), .002f, "angular acceleration torque");
    step(29);
    near(joint("turn").state.angle, 45, .02f, "half-second rotation");
    near(joint("lift").state.translation, .5f, .001f, "half-second travel");
    const auto& pose = joint("lift").state;
    near(glm::distance(pose.worldAnchor, slider.anchor), 0, .0001f, "slider starts at post");
    near(glm::distance(pose.worldAnchorB - pose.worldAnchor, pose.worldAxis * .5f), 0, .001f,
         "slider endpoint in motion");
    check(c.contacts.empty(), "connected bodies ignore each other");
    script.call("update", c);
    step(15);
    near(joint("turn").state.angle, 22.5f, .02f, "motor reversal preserves hinge rest");
    near(joint("lift").state.translation, .25f, .001f, "motor reversal preserves slider rest");
    script.call("afterPhysics", c);
    step(30);
    near(joint("turn").state.angle, 30, .05f, "hinge upper stop");
    near(joint("lift").state.translation, .4f, .001f, "slider upper stop");
    auto brake = joint("turn");
    brake.motor->speed = -90;
    w.setJoint3D("turn", brake);
    step(5);
    brake.motor->speed = 0;
    w.setJoint3D("turn", brake);
    step(5);
    near(joint("turn").state.angle, 22.5f, .08f, "motor stops before lower limit");
    near(rotor.body3d->angularVelocity.z, 0, .001f, "zero target brakes the hinge");
    brake.motor->speed = -90;
    w.setJoint3D("turn", brake);
    step(25);
    near(joint("turn").state.angle, 0, .05f, "hinge lower stop");
    brake.motor->speed = 90;
    brake.breakTorque = 8;
    w.setJoint3D("turn", brake);
    step();
    check(joint("turn").state.broken && joint("turn").state.torque.z > 8, "dynamic torque release");
    brake.breakTorque = 0;
    brake.motor.reset();
    brake.limits.reset();
    w.setJoint3D("turn", brake);
    step();
    check(!joint("turn").state.broken && joint("turn").state.active, "repair creates a fresh joint");
    weight.body3d->gravity = true;
    w.solver3d.substeps = 4;
    script.call("start", c);
    step();
    const auto& pin = joint("pin");
    check(!pin.enabled && pin.state.broken && !pin.state.active, "overloaded fixed joint releases");
    near(pin.state.force.y, 9.81f, .001f, "preserve breaking force");
    check(weight.position.y < -.0001f, "remaining substeps no longer enforce the broken joint");
    step(5);
    check(weight.position.y < -.02f && pin.state.broken, "broken stays detached");
    auto replacement = pin;
    replacement.type = "ball";
    replacement.enabled = true;
    replacement.anchor = weight.position;
    replacement.breakForce = 0;
    w.setJoint3D("pin", replacement);
    const auto anchor = weight.position;
    w.angularImpulse3D("weight", {.5f, 0, 0});
    step(12);
    near(glm::distance(weight.position, anchor), 0, .0005f, "ball joint keeps its anchor");
    check(weight.rotation.x > 20 && !joint("pin").state.broken, "ball joint rotates freely");
    w.destroy("weight");
    make("weight", 4);
    step();
    check(!w.joints3D().contains("pin"), "replacement body has no old constraints");
    rotor.body3d->density = 2;
    step();
    check(joint("turn").state.active, "joint reattached when collider changes");
    w.destroy("stand");
    step();
    check(w.joints3D().empty(), "no dangling links on shared endpoint deletion");
    w.create("drive").body3d.emplace().type = "kinematic";
    auto& driver = w.get("drive");
    driver.body3d->lockRotation = false;
    driver.body3d->velocity = {0, 1, 0};
    driver.body3d->angularVelocity = {0, 90, 0};
    auto& follower = make("follower", 1);
    follower.body3d->localOffset = {.1f, 0, 0};
    Joint3D gear;
    gear.type = "hinge";
    gear.a = "drive";
    gear.b = "follower";
    gear.anchor = {1, 0, 0};
    gear.axis = {3, 0, 0};
    w.setJoint3D("gear", gear);
    step(60);
    const auto& target = joint("gear").state;
    near(glm::distance(target.worldAnchor, Vec3(0, 1, -1)), 0, .001f, "moving hinge frame");
    near(glm::distance(target.worldAnchorB, target.worldAnchor), 0, .001f, "rotating off-center follower");
    near(glm::distance(target.worldAxis, Vec3(0, 0, -1)), 0, .001f, "unit axis follows first body");
    const auto stop = target.worldAnchor;
    driver.body3d->angularVelocity = driver.body3d->velocity = Vec3(0);
    step();
    near(glm::distance(target.worldAnchor, stop), 0, .0001f, "kinematic target stops without an extra substep");
    near(glm::distance(target.worldAnchorB, stop), 0, .001f, "substepped follower stops on the anchor");

    World tilted;
    Physics rig;
    auto& upper = tilted.create("upper");
    upper.body3d.emplace().type = "kinematic";
    upper.body3d->lockRotation = false;
    auto& lower = tilted.create("lower");
    lower.body3d.emplace().type = "dynamic";
    lower.body3d->lockRotation = false;
    lower.body3d->gravity = false;
    lower.rotation.x = 70;
    Joint3D elbow;
    elbow.type = "hinge";
    elbow.a = "upper";
    elbow.b = "lower";
    elbow.axis = {1, 0, 0};
    elbow.limits = Vec2(-70, 75);
    tilted.setJoint3D("elbow", elbow);
    rig.sync(tilted);
    for (float bend : {0.f, 35.f, -25.f}) {
        upper.rotation.y = 65;
        lower.rotation = {70 + bend, 65, 0};
        rig.step(tilted, c.contacts);
        near(tilted.joints3D().at("elbow").state.angle, bend, .001f, "bend excludes shared world rotation");
    }
    tilted.destroy("upper");
    for (float yaw : {89.999f, -89.999f, 90.f, -90.f}) {
        lower.rotation = {70, yaw, 17};
        const auto expected = lower.matrix();
        rig.step(tilted, c.contacts);
        for (int i = 0; i < 3; ++i)
            near(glm::distance(lower.matrix()[i], expected[i]), 0, .00001f, "recover near-vertical body axes");
    }

    // A joint created on a touching pair invalidates contacts. Detaching it
    // must restore collision without replacing either endpoint.
    World pair;
    auto& base = pair.create("base");
    base.body3d.emplace();
    auto& block = pair.create("block");
    block.position = {0, .99f, 0};
    auto& dynamic = block.body3d.emplace();
    dynamic.type = "dynamic";
    dynamic.gravity = false;
    dynamic.lockRotation = false;
    rig.step(pair, c.contacts);
    check(c.contacts.size() == 1, "initial resting pair");
    Joint3D pinJoint;
    pinJoint.a = "base";
    pinJoint.b = "block";
    pinJoint.type = "hinge";
    pinJoint.axis = {2, 1, 3};
    pinJoint.anchor = block.position;
    pair.setJoint3D("pin", pinJoint);
    const Vec3 transverse{3, -3, -1};
    pair.torque3D("block", transverse);
    rig.step(pair, c.contacts);
    check(c.contacts.empty(), "joint suppresses an existing contact");
    near(glm::length(pair.joints3D().at("pin").state.torque + transverse), 0, .001f,
         "hinge transverse reaction is expressed in world axes");
    pinJoint.type = "slider";
    pair.setJoint3D("pin", pinJoint);
    pair.force3D("block", transverse);
    rig.step(pair, c.contacts);
    near(glm::length(pair.joints3D().at("pin").state.force + transverse), 0, .001f,
         "slider transverse reaction is expressed in world axes");
    pair.setJoint3D("pin", {});
    rig.step(pair, c.contacts);
    check(c.contacts.size() == 1 && c.contacts[0].began, "detaching restores collision on the same pair");
}
