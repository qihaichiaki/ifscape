// Two short strands with reversed node indices and a separately authored
// terminal ornament. No external skeleton, renderer or simulation time.
animation::Rig ribbonRig() {
    using namespace animation;
    Rig rig;
    rig.nodes.resize(7);
    rig.parents = {1, 2, -1, 4, 5, -1, -1};
    rig.nodeNames = {{"l-tip", 0}, {"l-mid", 1}, {"l", 2}, {"r-tip", 3}, {"r-mid", 4}, {"r", 5}, {"body", 6}};
    for (size_t i = 0; i < rig.nodes.size(); ++i)
        rig.nodes[i].parent = rig.parents[i];
    rig.nodes[2].translation = Vec3(-.04f, 0, 0);
    rig.nodes[5].translation = Vec3(.04f, 0, 0);
    for (size_t i : {0, 1, 3, 4})
        rig.nodes[i].translation = Vec3(0, -.18f, 0);
    rig.hierarchy.build(rig.nodes);
    rig.skins.push_back({{0, 1}, {Mat4(1), Mat4(1)}});
    return rig;
}

void rigidRigProxyTests() {
    // Shape replacement invalidates cached manifolds. Verify that a moving
    // actor touching the ground can share its solver with a differently
    // sized obstacle without changing the continuing pose.
    articulation::Settings settings;
    settings.gravity = {0, -9.81f, 0};
    settings.iterations = 10;
    settings.warmup = settings.substeps = 2;
    auto& ball = settings.bodies.emplace_back();
    ball.bind = {{0, .35f, 0}, glm::angleAxis(.31f, glm::normalize(Vec3(.3f, 1, .9f)))};
    ball.mode = ball.group = 1;
    ball.mask = 65535;
    ball.mass = 1;
    ball.friction = .9f;
    ball.size = {.31f, .29f, .23f};
    auto isolated = articulation::create(settings);
    auto shared = articulation::create(settings);
    SpringObstacle3D a{{0, -.5f, 0}, {4, 1, 5}}, b{{0, -.5f, 0}, {8, 1, 7}};
    articulation::History control, actor, other;
    auto advance = [&](auto& world, auto& state, Vec3 origin, const SpringObstacle3D* obstacle, float unit = 1) {
        SpringTick3D tick;
        if (obstacle)
            tick.obstacles = {obstacle, 1};
        articulation::History next;
        next.targets.push_back(ball.bind);
        SpringReport3D report;
        world->step(next, state.checkpoint ? &state : nullptr, origin, unit, tick, report);
        state = std::move(next);
        return report.obstacles;
    };
    for (int i = 0; i < 24; ++i) {
        const Vec3 origin(.002f * i, 0, .009f * std::sin(.14f * i));
        auto hits = advance(isolated, control, origin, &a);
        auto sharedHits = advance(shared, actor, origin, &a);
        advance(shared, other, Vec3(0), &b);
        check(hits == sharedHits && control.solved[0].center == actor.solved[0].center &&
                  control.solved[0].rotation == actor.solved[0].rotation,
              "rigidRig scenery history is independent of other actors");
    }

    SpringObstacle3D large{{0, -1.02f, 0}, {4, 2.000005f, 4}};
    other = {};
    advance(shared, other, Vec3(0), &large, .00001f);
    other = {};
    check(advance(shared, other, Vec3(0), nullptr) == 0, "rigidRig unused scenery has no active contacts");
}

void rigidRigRedundantJointTests() {
    // A seam constrained along X by two animation anchors. Loading only
    // one anchor produces equal and opposite impulses. Once at rest, a
    // small change of basis must not release that old load along free Y.
    articulation::Settings settings;
    settings.iterations = 10;
    settings.substeps = 1;
    for (unsigned i = 0; i < 3; ++i) {
        auto& body = settings.bodies.emplace_back();
        body.bind = {Vec3(0), glm::quat(1, 0, 0, 0)};
        body.size.x = .1f;
        body.mass = 1;
        body.mode = i == 2;
    }
    for (unsigned i = 0; i < 2; ++i) {
        auto& joint = settings.joints.emplace_back();
        joint.bind = settings.bodies[i].bind;
        joint.a = i;
        joint.b = 2;
        joint.minTravel = Vec3(0, 1, 1); // reversed bounds are free
        joint.minAngle = Vec3(1);
    }
    auto solver = articulation::create(settings);
    articulation::History state;
    for (int tick = 0; tick < 1810; ++tick) {
        articulation::History next;
        next.targets.assign(3, settings.bodies.front().bind);
        next.targets[0].center.x = std::min(tick, 12) * .0005f;
        if (tick >= 1800)
            next.targets[0].rotation = glm::angleAxis(.06f, Vec3(0, 0, 1));
        SpringReport3D report;
        solver->step(next, tick ? &state : nullptr, Vec3(0), 1, {}, report);
        state = std::move(next);
    }
    check(std::abs(state.solved[2].center.y) < .005f, "rigidRig redundant anchors cannot launch a resting seam");
}

void grantLoadTests() {
    using animation::GrantTransform;
    using articulation::Frame;
    // Compare virtual work at an inherited child with work at its
    // author's source body. Pivots differ and angular axes do not align.
    const Vec3 pivot(-.2f, .6f, .14f), point(.3f, .9f, .21f), lever(.11f, .01f, -.17f);
    const Vec3 force(-.6f, .28f, .14f), speed(.7f, .12f, -.9f), spin(.3f, -.6f, .11f);
    const Frame target{{.25f, -.1f, 0}, glm::angleAxis(.32f, Vec3(1, 0, 0))};
    for (const float turn : {0.f, .9f, -.8f, 1.f, 1.5f})
        for (const float theta : {0.f, 1.2f, 3.12f}) {
            const auto initial = glm::angleAxis(theta, Vec3(0, 1, 0)) * target.rotation;
            const auto at = [&](float dt) {
                const Frame body{speed * dt, glm::angleAxis(dt * glm::length(spin), glm::normalize(spin)) * initial};
                return GrantTransform(body, target, lever, pivot, .35f, turn);
            };
            constexpr float h = .002f;
            const auto velocity = (at(h).point(point) - at(-h).point(point)) / (2*h);
            const auto grant = at(0);
            const auto torque = grant.torque(grant.point(point)) * force;
            const auto work = glm::dot(spin, torque) + .35f * glm::dot(speed, force);
            check(std::abs(work - glm::dot(velocity, force)) < .0001f,
                  "pulling back a grant impulse preserves virtual work");
        }
}

void rigidSkinSupportTests() {
    using namespace animation;
    auto rig = ribbonRig();
    Mesh mesh;
    mesh.model = "assets/ribbon.glb";
    rig.bindPose = rig.evaluate(mesh);
    // A light panel 4 mm in front of a four-times heavier, independently
    // animated pad. Only the surface constraint transfers momentum.
    auto data = Json::parse(R"({
      "schema":"ifscape.rigidRig/1","unit":0.1,"gravity":[0,0,0],"substeps":1,
      "bodies":[
        {"node":"l-mid","mode":1,"group":6,"mask":0,"shape":0,"size":[0.2,0,0],
         "center":[-0.4,-1.8,0],"yxz":[0,0,0],"mass":1},
        {"node":"r-mid","mode":1,"group":15,"mask":0,"shape":0,"size":[0.2,0,0],
         "center":[0.4,-1.8,0],"yxz":[0,0,0],"mass":4}],
      "joints":[],
      "surfaceFit":{"groups":[6],"pressureHz":10,"passes":1},
      "skinContacts":[{"support":{"thickness":0.02,"friction":0.2,"triangles":[[0,1,2]],
         "vertices":[[{"node":"r-mid","offset":[-0.076,-0.06,-0.05]}],
                     [{"node":"r-mid","offset":[-0.076,-0.06,0.05]}],
                     [{"node":"r-mid","offset":[-0.076,0.06,0]}]]},
         "radius":0.014,"compliance":0,"samples":[[{"node":"l-mid","offset":[0,0,0]}]]}]
    })");
    const auto compile = [&] { return std::make_shared<const SpringProfile>(rig, mesh.model, data); };
    const auto run = [&] {
        auto actor = mesh;
        auto profile = compile();
        auto advance = [&] { return advanceSprings(rig, actor, Mat4(1), profile, {}); };
        const auto initial = advance();
        check(!initial.supportImpulses && std::abs(initial.maxShift - .01f) < 1.e-6f &&
              rig.evaluate(actor).matrices[4][3].x == .04f, "skin support fits only the cloth without preloading");
        SpringTick3D save, load;
        save.seconds = load.seconds = 0;
        save.saveSlot = 2;
        load.loadSlot = 2;
        advanceSprings(rig, actor, Mat4(1), profile, save);
        auto earlier = actor;
        const auto step = advance();
        const auto state = actor.springs->rigid->history.solved;
        const float a = state[0].center.x + .4f, b = state[1].center.x - .4f;
        check(step.supportImpulses == 1 && !step.surfaceImpulses && a < 0 && b > 0 &&
              std::abs(a+4*b) < 1.e-6f, "skin contact conserves momentum across dynamic groups");
        const auto after = actor.springs;
        advanceSprings(rig, actor, Mat4(1), profile, load);
        check(actor.springs == earlier.springs, "restore actor bookmark without a solver step");
        advance();
        check(actor.springs->rigid->history.solved[0].center == state[0].center,
              "support constraint has no stale actor multipliers");
        advanceSprings(rig, actor, Mat4(1), profile, save);
        advanceSprings(rig, earlier, Mat4(1), profile, load);
        check(earlier.springs != after && earlier.springs != actor.springs,
              "previous world snapshots keep their own bookmark");
        save.reset = true;
        save.saveSlot = 1;
        advanceSprings(rig, actor, Mat4(1), profile, save);
        rejects([&] { advanceSprings(rig, actor, Mat4(1), profile, load); }, "reset clears old bookmarks");
        load.loadSlot = 1;
        advanceSprings(rig, actor, Mat4(1), profile, load);
        load.seconds = .01f;
        rejects([&] { advanceSprings(rig, actor, Mat4(1), profile, load); }, "load cannot advance simulation");
        Spring3D::reset(actor);
        check(!actor.springSlots && !actor.springs, "release all saved states with the actor");
        return a;
    };
    const auto first = run();
    auto& contact = data["skinContacts"][0];
    {
        // Independent sample ranges must not leak velocity into another
        // surface when the compacted pressure array changes size.
        auto optional = data;
        auto& sheet = optional["skinContacts"][0];
        sheet["unlessParts"] = 4;
        sheet["sampleParts"] = Json::parse(R"([{"count":1,"parts":1}])");
        optional["bodies"][0]["parts"] = 1;
        const auto build = [&] { return std::make_shared<const SpringProfile>(rig, mesh.model, optional); };
        auto actor = mesh;
        auto profile = build();
        const auto step = [&](unsigned disabled) {
            SpringTick3D tick;
            tick.disabledParts = disabled;
            return advanceSprings(rig, actor, Mat4(1), profile, tick);
        };
        check(!step(0).skinContacts && !step(0).supportImpulses, "conditional support initially absent");
        check(step(4).supportImpulses == 1, "alternative skin receives pressure when its cover is off");
        const auto pad = actor.springs->rigid->history.solved[1].center.x;
        const auto off = step(5);
        check(!off.reset && !off.supportImpulses && !off.skinContacts && off.maxShift == 0 && off.rigidBodies == 1 &&
                  actor.springs->rigid->history.solved[1].center.x > pad,
              "removing probes releases pressure without stopping the supporting body");
        check(step(4).rigidBodies == 2, "reinserting a panel restores its samples");
        sheet["sampleParts"][0]["count"] = 2;
        rejects(build, "invalid skin part range");
    }
    auto sample = contact["samples"][0];
    contact["samples"].push_back(sample);
    check(run() == first, "duplicate seam points do not multiply paired impulses");
    {
        // The weighted tip's parent receives half of the motion of
        // a separate dynamic source on another branch.
        auto inherited = data;
        auto& body = inherited["bodies"][1];
        body["node"] = "body";
        body["center"] = {.4, 0, 0};
        inherited["grants"] = Json::parse(R"([{"source":"body","node":"r-mid","shift":0.5,"turn":0.9}])");
        for (auto& v : inherited["skinContacts"][0]["support"]["vertices"]) {
            v[0]["node"] = "r-tip";
            v[0]["offset"][1] = v[0]["offset"][1].get<float>() + .18f;
        }
        auto actor = mesh;
        auto profile = std::make_shared<const SpringProfile>(rig, mesh.model, inherited);
        advanceSprings(rig, actor, Mat4(1), profile, {});
        const auto report = advanceSprings(rig, actor, Mat4(1), profile, {});
        const auto& solved = actor.springs->rigid->history.solved;
        const auto a = solved[0].center.x + .4f, b = solved[1].center.x - .4f;
        check(report.supportImpulses == 1 && a < 0 && b > 0 && std::abs(.5f*a + 4*b) < 1.e-6f,
              "inherited support transfers contact through its source writer only once");
    }
    // Use a tracked arm instead of the translating panel. Skin probes
    // alone can drive a joint, without any auxiliary collision bodies.
    auto arm = data;
    auto& patch = arm["skinContacts"][0];
    auto& pad = patch["support"];
    patch["samples"] = Json::parse(R"([[{"node":"body","offset":[-0.04,-0.18,0]}]])");
    const auto drive = Json::parse(R"([{"node":"body","hinge":[0,0,1],"frequency":4,"inertia":26}])");
    arm["drives"] = drive;
    const auto build = [&] { return std::make_shared<const SpringProfile>(rig, mesh.model, arm); };
    // Entirely through the moving face in one solver step. The pulse
    // must be absent for a parallel miss, a back face and a retreat.
    const auto crossing = [&](bool continuous, bool exterior, float start, float end, float y, unsigned disabled = 0) {
        auto source = arm;
        auto& c = source["skinContacts"][0];
        auto& s = c["support"];
        c["radius"] = .003;
        if (exterior) {
            source["surfaceFit"]["groups"].push_back(15);
            s["inside"] = "r";
            if (!continuous)
                source.erase("drives");
            s["outerFit"] = {{"samples", c["samples"]}, {"continuous", continuous}};
            c["samples"] = Json::parse(R"([[{"node":"l-mid","offset":[-0.35,0,0]}]])");
            source["bodies"][0]["parts"] = 1;
            c["sampleParts"] = Json::parse(R"([{"count":1,"parts":1}])");
            s["outerFit"]["sampleParts"] = Json::parse(R"([{"count":1,"parts":2}])");
        } else {
            s["continuous"] = continuous;
            s["stiffness"] = 500;
            s["dissipation"] = .125;
        }
        Mesh actor = mesh;
        auto profile = std::make_shared<const SpringProfile>(rig, mesh.model, source);
        rig.nodes[6].translation = {start, y, 0};
        SpringTick3D tick;
        tick.disabledParts = disabled;
        advanceSprings(rig, actor, Mat4(1), profile, tick);
        rig.nodes[6].translation.x = end;
        const auto report = advanceSprings(rig, actor, Mat4(1), profile, tick);
        rig.nodes[6].translation = Vec3(0);
        return report;
    };
    for (bool exterior : {false, true}) {
        const auto hit = crossing(true, exterior, -.053f, .05f, 0);
        check(hit.supportImpulses == 1 && hit.trackedImpulses == 1 && hit.maxDeflection > 0,
              "predictive contact loads the arm and triangle before they exchange sides");
        check(!crossing(false, exterior, -.053f, .05f, 0).supportImpulses &&
                  !crossing(true, exterior, .05f, -.053f, 0).supportImpulses &&
                  !crossing(true, exterior, -.053f, .05f, .1f).supportImpulses &&
                  !crossing(true, exterior, -.053f, -.09f, 0).supportImpulses &&
                  !crossing(true, exterior, -.053f, 0, 0).supportImpulses,
              "swept skin rejects back travel, lateral misses and a close but open gap");
    }
    const auto single = crossing(true, true, -.053f, .05f, 0, 1);
    check(single.rigidBodies == 1 && single.supportImpulses == 1 && single.trackedImpulses == 1 &&
              !crossing(true, true, -.053f, .05f, 0, 3).supportImpulses,
          "exterior contacts remain independently selectable without an inner layer");
    pad["continuous"] = true;
    pad["inside"] = "r";
    rejects(build, "continuous support requires an oriented patch");
    pad.erase("inside");
    pad.erase("continuous");
    pad["stiffness"] = 500;
    rejects(build, "skin support stiffness needs dissipation");
    pad["dissipation"] = .125;
    const auto press = [&](float radius, bool dynamic) {
        patch["radius"] = radius;
        auto actor = mesh;
        auto profile = build();
        advanceSprings(rig, actor, Mat4(1), profile, {});
        const auto report = advanceSprings(rig, actor, Mat4(1), profile, {});
        const auto& state = *actor.springs->rigid;
        const float angle = state.tracking[0].angle.z;
        const auto x = state.history.solved[1].center.x;
        check(report.trackedImpulses == 1 && report.supportImpulses == 1 && angle < 0 &&
                  (dynamic ? x > .4f : x == .4f) && state.history.solved[0].center.x == -.4f,
              "pressure drives the probe away, loading only the touched dynamic support");
        return -angle;
    };
    const auto deep = press(.014f, true);
    check(press(.0041f, true) < .02f * deep, "first touch creates negligible force");
    arm.erase("drives");
    {
        auto actor = mesh;
        auto profile = build();
        advanceSprings(rig, actor, Mat4(1), profile, {});
        const auto step = advanceSprings(rig, actor, Mat4(1), profile, {});
        check(step.supportImpulses == 1 && !step.trackedImpulses &&
                  actor.springs->rigid->history.solved[1].center.x > .4f,
              "an animated probe still moves the dynamic pad");
    }
    for (auto& v : pad["vertices"]) {
        v[0]["node"] = "r";
        v[0]["offset"][1] = v[0]["offset"][1].get<float>() - .18f;
    }
    rejects(build, "two animated surfaces have no contact response");
    arm["drives"] = drive;
    press(.014f, false);
    pad["outerFit"]["samples"] = patch["samples"];
    rejects(build, "an unlayered rigid surface cannot receive outer fitting");

    contact["support"]["triangles"][0][2] = 3;
    rejects(compile, "skin support rejects invalid indices");
    contact["support"]["triangles"][0][2] = 2;
    data["surfaceFit"]["groups"].push_back(15);
    auto& surface = contact["support"];
    rejects(compile, "moving sheets need an oriented order");
    surface["reverse"] = true;
    rejects(compile, "no reverse queries on an unoriented support");
    surface["inside"] = "body";
    const auto layer = [&](float pole, bool reverse) {
        surface["insideOffset"] = {pole, -.18, 0};
        surface["reverse"] = reverse;
        auto actor = mesh;
        auto profile = compile();
        const auto fitted = advanceSprings(rig, actor, Mat4(1), profile, {});
        const auto& shifts = actor.springs->rigid->shifts;
        constexpr float expected = -.005f;
        check(std::abs(fitted.maxShift - .005f) < 1.e-6f && std::abs(shifts[1].x - expected) < 1.e-6f &&
                  std::abs(shifts[4].x + expected) < 1.e-6f,
              "layer probes refit and share residual displacement on both sheets");
        const auto report = advanceSprings(rig, actor, Mat4(1), profile, {});
        check(report.supportImpulses == 1 &&
                  std::abs(actor.springs->rigid->history.solved[0].center.x + .4f - first) < 1.e-6f,
              "ordered ray returns the same momentum on either side of the common plane");
    };
    layer(.2f, false);
    layer(-.2f, true);
    surface["outerFit"]["samples"] = contact["samples"];
    rejects(compile, "outer fitting never projects fitted cloth against itself");
    surface.erase("outerFit");
    surface["vertices"][0] = sample;
    rejects(compile, "a fitted carrier cannot back its own surface");
}

void articulatedDriveTests() {
    // Two aligned one-unit links with parallel hinges. The second has
    // a 2 kg load halfway along it. With unit rotary inertias the mass
    // matrix is [[6.5, 2.5], [2.5, 1.5]]. A point impulse at x=2 yields
    // [2,1] of generalized momentum, blocked components must be ignored.
    articulation::Motor root, tip;
    root.inertia = tip.inertia = 1;
    root.hinge = tip.hinge = true;
    root.axis = tip.axis = Vec3(0, 0, 1);
    tip.parent = 0;
    tip.mass = 2;
    tip.center = Vec3(.5f, 0, 0);
    articulation::MotorSample samples[2]{{&root}, {&tip}};
    samples[1].pivot.center = {1, 0, 0};
    samples[0].impulse = {0, 1, 2};
    samples[1].impulse = {2, 0, 1};
    glm::mat3 inv[4];
    articulation::solveDriveMass(samples, 1.f / 120, inv);
    check(glm::distance(samples[0].prediction, Vec3(0, 0, 1.f/7)) < 1.e-6f &&
          glm::distance(samples[1].prediction, Vec3(0, 0, 3.f/7)) < 1.e-6f,
          "coupled joint velocities include distal inertia and respect hinge axes");
    check(std::abs(inv[1][2].z + 5.f/7) < 1.e-6f && std::abs(inv[2][2].z - inv[1][2].z) < 1.e-6f,
          "point responses are reciprocal across joints");
    samples[1].pivot.rotation = glm::angleAxis(glm::half_pi<float>(), Vec3(0, 0, 1));
    tip.omega = 5;
    root.omega = 8;
    tip.damping = root.damping = 1;
    articulation::solveDriveMass(samples, 1.f/120, inv);
    const auto a = samples[0].prediction.z, b = samples[1].prediction.z;
    // With the elbow bent 90 degrees M is now [[4.5,1.5],[1.5,1.5]].
    const float g = 1.f + 8.f/120, h = 1.f + 5.f/120;
    check(std::abs(4.5f*g*g*a + 1.5f*b - 2) < 2.e-6f && std::abs(1.5f*a + 1.5f*h*h*b - 1) < 2.e-6f,
          "bent limb updates its lever arms and includes implicit drive impedance");
}

void rigidRigTests() {
    articulatedDriveTests();
    grantLoadTests();
    rigidSkinSupportTests();
    rigidRigProxyTests();
    rigidRigRedundantJointTests();
    using namespace animation;
    auto rig = ribbonRig();
    Mesh mesh;
    mesh.model = "assets/ribbon.glb";
    rig.bindPose = rig.evaluate(mesh);
    auto source = Json::parse(R"({
      "schema":"ifscape.rigidRig/1", "unit":0.1, "gravity":[0,-98,0],
      "bodies":[
        {"node":"l","mode":0,"group":0,"mask":0,"shape":1,"size":[0.2,0.1,0.3],
         "center":[-0.4,0,0],"yxz":[0,0,0]},
        {"node":"l-mid","mode":1,"group":15,"mask":1,"shape":2,"size":[0.2,1,0],
         "center":[-0.4,-1.8,0],"yxz":[0,0,0],"drag":0.9,"spin":2}
      ],
      "joints":[{"a":0,"b":1,"center":[-0.4,0,0],"yxz":[0,0,0],
                 "minTravel":[0,1,0],"maxTravel":[0,0,0],"minAngle":[0,0,0],"maxAngle":[0,0,0]}],
      "grants":[{"source":"l-mid","node":"r-mid","shift":0.5,"turn":0.8}]
    })");
    const auto compile = [&](const Json& data) { return std::make_shared<const SpringProfile>(rig, mesh.model, data); };
    const auto profile = compile(source);
    const Mat4 identity(1);
    const auto advance = [&](Mesh& actor, const Mat4& world) { return advanceSprings(rig, actor, world, profile, {}); };
    const auto first = advance(mesh, identity);
    auto fork = mesh;
    const auto next = advance(mesh, identity);
    const auto pose = rig.evaluate(mesh);
    const float dy = pose.matrices[1][3].y + .18f;
    check(first.reset && !next.reset && next.joints == 1 && next.rigidBodies == 2 && next.constraints == 1 &&
              next.rigidSubsteps == 2 && dy < -.001f && next.rmsSpeed > 0 &&
              std::abs(pose.matrices[3][3].y + .36f - .5f * dy) < 1.e-5f,
          "rigidRig free Y and post-physics grant on a reversed hierarchy");
    auto spin = glm::mat4_cast(glm::angleAxis(1.24f, Vec3(0, 1, 0)));
    spin[0] *= .9999999f;
    check(!advance(mesh, spin).reset, "rigidRig rotating actor does not reinitialize on rounding noise");
    spin[3][0] = 8;
    check(advance(mesh, spin).reset, "rigidRig teleport resets motion");
    advance(fork, identity);
    check(rig.evaluate(fork).matrices == pose.matrices && rig.evaluate(fork).matrices == pose.matrices,
          "rigidRig checkpoint resumes independently after another actor and repeat sampling");
    {
        auto optional = source;
        optional["bodies"][1]["anyParts"] = 3;
        const auto shared = compile(optional);
        auto actor = mesh;
        const auto step = [&](Mesh& instance, unsigned disabled) {
            SpringTick3D tick;
            tick.disabledParts = disabled;
            return advanceSprings(rig, instance, identity, shared, tick);
        };
        step(actor, 0);
        auto copy = actor;
        const auto detached = step(actor, 3);
        check(!detached.reset && !detached.joints && !detached.constraints && detached.rigidBodies == 1 &&
                  rig.evaluate(actor).matrices == rig.bindPose.matrices,
              "optional body and its grants and constraints are absent");
        const auto remaining = step(copy, 1);
        check(remaining.constraints == 1 && remaining.rigidBodies == 2 && rig.evaluate(copy).matrices == pose.matrices,
              "another actor keeps the shared attachment with one piece equipped");
        const auto attached = step(actor, 0);
        check(!attached.reset && attached.constraints == 1 && rig.evaluate(actor).matrices == pose.matrices,
              "reattach in the current pose without stale warm start");
        optional["bodies"][1]["parts"] = -1;
        rejects([&] { compile(optional); }, "reject invalid body part mask");
    }

    // A skin sample at the end of a non-driven tip transfers its load to
    // the nearest translating body. The grant uses the unprojected motion.
    auto contact = source;
    contact["joints"] = Json::array();
    contact["gravity"] = {0, 0, 0};
    contact["colliders"] = Json::parse(R"({
      "sphere":{"nodeA":"body", "a":[0,-0.36,0], "radius":0.065}
    })");
    contact["skinContacts"] = Json::parse(R"([
      {"samples":[[{"node":"l-tip","offset":[0,0,0]}]],"collide":["sphere"],"compliance":0}
    ])");
    auto pressure = compile(contact);
    auto touching = advanceSprings(rig, mesh, identity, pressure, {});
    auto fitted = rig.evaluate(mesh);
    check(touching.skinContacts == 1 && std::abs(touching.maxShift - .025f) < 1.e-5f && std::abs(fitted.matrices[0][3].x + .065f) < 1.e-5f &&
              std::abs(fitted.matrices[1][3].x + .065f) < 1.e-5f && std::abs(fitted.matrices[3][3].x - .04f) < 1.e-5f &&
              fitted.matrices == rig.evaluate(mesh).matrices,
          "rigidRig skin pressure follows carriers without moving the grant");
    auto branch = mesh;
    auto later = advanceSprings(rig, mesh, identity, pressure, {});
    advanceSprings(rig, branch, identity, pressure, {});
    check(!later.reset && later.rmsSpeed < 1.e-5f && rig.evaluate(mesh).matrices == rig.evaluate(branch).matrices,
          "rigidRig projected contact never re-enters the physical velocity");
    // A thin sphere crosses between two separated endpoints. More
    // iterations of a discrete projection cannot detect this crossing.
    auto swipe = contact;
    swipe["substeps"] = 1;
    swipe["surfaceFit"] = Json::parse(R"({"groups":[15],"pressureHz":8,"response":0.015})");
    auto& sphere = swipe["colliders"]["sphere"];
    sphere["radius"] = .012;
    sphere["wrap"] = .2; // must not enlarge the contact radius
    sphere["inside"] = "l";
    sphere["friction"] = .2;
    const auto stroke = [&](bool continuous, int steps) {
        sphere["continuous"] = continuous;
        swipe["substeps"] = steps;
        auto config = compile(swipe);
        Mesh actor;
        actor.model = mesh.model;
        rig.nodes[6].translation.x = -.13f;
        const auto rest = advanceSprings(rig, actor, identity, config, {});
        check(rest.maxShift == 0 && rest.skinContacts == 0, "rigidRig wrap cannot reach across a gap");
        rig.nodes[6].translation.x = .05f;
        const auto run = advanceSprings(rig, actor, identity, config, {});
        const auto result = rig.evaluate(actor);
        check(result.matrices[6][3].x == .05f && run.maxDeflection == 0,
              "rigidRig pressure never writes to the moving kinematic");
        rig.nodes[6].translation.x = 0;
        return run;
    };
    const auto miss = stroke(false, 1);
    const auto swept = stroke(true, 1);
    const auto divided = stroke(false, 2);
    check(!miss.surfaceImpulses && !miss.surfaceSweeps && !miss.maxShift &&
              swept.surfaceSweeps == 1 && swept.surfaceImpulses == 1 && swept.rmsSpeed > 0 &&
              !swept.maxShift && divided.surfaceImpulses == 1 && !divided.surfaceSweeps,
          "rigidRig sweep and substep sampling apply real contact impulses between logic ticks");
    // Give only the moving body finite inertia about a tracked axis.
    // The second kinematic witnesses the actual substep endpoint in Jolt.
    auto tracked = swipe;
    tracked["bodies"].push_back(Json::parse(R"({
        "node":"body","mode":0,"group":0,"mask":0,"shape":0,"size":[0.1,0,0],
        "center":[0,-3.6,0],"yxz":[0,0,0]})"));
    auto& pad = tracked["colliders"]["sphere"];
    pad["radius"] = .053;
    pad["inside"] = "body";
    pad["insideOffset"] = {-.14, -.36, 0};
    auto& drives = tracked["drives"];
    drives = Json::parse(R"([{"node":"body","inertia":26,"frequency":4,"hinge":[0,0,1]}])");
    const auto push = [&](bool reacts) {
        const auto config = compile(tracked);
        Mesh actor;
        actor.model = mesh.model;
        const auto step = [&](float x) {
            rig.nodes[6].translation.x = x;
            return advanceSprings(rig, actor, identity, config, {});
        };
        step(.06f);
        const auto clear = step(.06f);
        check(!clear.trackedImpulses && !clear.maxDeflection &&
                  rig.evaluate(actor).matrices[6] == glm::translate(Mat4(1), Vec3(.06f, 0, 0)),
              "rigidRig no correction without pressure");
        step(0);
        auto earlier = actor;
        const auto loaded = step(0);
        const auto posed = rig.evaluate(actor).matrices;
        const auto& history = actor.springs->rigid->history;
        const auto tip = Vec3(posed[6] * Vec4(0, -.36f, 0, 1));
        check(glm::distance(tip, history.solved[2].center * .1f) < 1.e-5f && history.targets[2].center.x == 0,
              "rigidRig carries the changed pose to Jolt without moving the goal");
        check(loaded.surfaceImpulses && (reacts ? loaded.trackedImpulses && loaded.maxDeflection > 0 && tip.x > 0
                                                : !loaded.trackedImpulses && !loaded.maxDeflection && tip.x == 0),
              "rigidRig actual pressure transfers an opposite moment, back-face correction cannot pull");
        actor = earlier;
        step(0);
        check(rig.evaluate(actor).matrices == posed, "rigidRig restores actor-local joint history on retries");
        const auto release = step(.20f);
        if (reacts)
            check(release.maxDeflection > 0 && !release.trackedImpulses, "rigidRig actuator coasts when contact ends");
        for (int i = 0; i < 80; ++i)
            step(.20f);
        const auto rest = step(.20f);
        check(!rest.maxDeflection && rig.evaluate(actor).matrices[6] == glm::translate(Mat4(1), Vec3(.2f, 0, 0)),
              "rigidRig actuator returns to unmodified animation");
        rig.nodes[6].translation.x = 0;
        return loaded.rmsSpeed;
    };
    const auto compliant = push(true);
    pad["fitMargin"] = .03;
    check(push(true) == compliant, "rigidRig visual margin never generates pressure");
    pad.erase("fitMargin");
    drives[0]["inertia"] = 2600;
    check(push(true) > compliant, "rigidRig finite angular inertia reduces pressure on the moving panel");
    drives[0]["inertia"] = 26;
    pad["insideOffset"] = {.14, -.36, 0};
    push(false);
    // No skin contacts at all: take the actual Jolt contact wrench,
    // including its off-centre moment, on either side of the body pair.
    const auto native = [&](bool reverse, bool collide) {
        auto data = tracked;
        data.erase("surfaceFit");
        data.erase("skinContacts");
        data.erase("colliders");
        auto& padBody = data["bodies"][2];
        padBody["center"] = {0, -1.8, 0};
        padBody["size"] = {.18, 0, 0};
        padBody["mask"] = collide ? 32768 : 1;
        if (reverse)
            std::swap(data["bodies"][1], data["bodies"][2]);
        const auto config = compile(data);
        Mesh actor;
        actor.model = mesh.model;
        advanceSprings(rig, actor, identity, config, {});
        rig.nodes[6].translation.x = -.02f;
        const auto hit = advanceSprings(rig, actor, identity, config, {});
        const auto speed = actor.springs->rigid->tracking[0].velocity;
        check(!hit.surfaceImpulses &&
                  (collide ? hit.rigidReactions && speed.z > 0 : !hit.rigidReactions && speed == Vec3(0)),
              "rigidRig Jolt solved impulse honours filtering and contact torque sign");
        rig.nodes[6].translation.x = 0;
        advanceSprings(rig, actor, identity, config, {});
        const auto delta = actor.springs->rigid->tracking[0].angle;
        check(collide ? delta.z > 0 : delta == Vec3(0), "rigidRig native impulse moves tracked joint on next substep");
        return delta.z;
    };
    native(false, false);
    check(std::abs(native(false, true) - native(true, true)) < 1.e-5f,
          "rigidRig response independent of Jolt body order");
    drives[0]["center"] = {1, 0, 0};
    rejects([&] { compile(tracked); }, "rigidRig center needs a link mass");
    drives[0].erase("center");
    drives[0]["swing"] = {0, 1, 0};
    rejects([&] { compile(tracked); }, "rigidRig one subspace per actuator");
    drives[0].erase("hinge");
    drives[0]["node"] = "l-tip";
    rejects([&] { compile(tracked); }, "rigidRig tracked joint cannot descend from a dynamic writer");
    drives[0]["node"] = "r";
    rejects([&] { compile(tracked); }, "rigidRig drive needs a linked surface");
    swipe["surfaceFit"]["groups"] = {2};
    rejects([&] { compile(swipe); }, "rigidRig pressure cannot move an excluded group");
    swipe["surfaceFit"]["groups"] = {15,15};
    rejects([&] { compile(swipe); }, "rigidRig repeated surface group");
    swipe["surfaceFit"].erase("groups");
    swipe["surfaceFit"]["pressureHz"] = 0;
    rejects([&] { compile(swipe); }, "rigidRig friction requires physical pressure");

    auto edge = contact;
    edge["skinContacts"].push_back(Json::parse(R"({
        "a":[{"node":"r-tip","offset":[0,0,0]}],
        "b":[{"node":"l-tip","offset":[0,0,0]}],
        "maxStretch":1.125, "anchorA":true, "compliance":0
    })"));
    auto limited = advanceSprings(rig, mesh, identity, compile(edge), {});
    check(limited.skinContacts == 2 && std::abs(limited.maxShift - .010f) < 1.e-5f,
          "rigidRig limits extension of a weighted edge under pressure");
    edge["skinContacts"][1]["fraction"] = .75;
    rejects([&] { compile(edge); }, "rigidRig distinguishes spacing and maximum extension");
    // The sphere pushes right through the seam. A one-sided ordered contact
    // keeps the right strand anchored and the left one .06 m away.
    contact["colliders"]["sphere"]["a"] = {-.06, -.36, 0};
    contact["skinContacts"].push_back(Json::parse(R"({
       "a":[{"node":"r-tip","offset":[0,0,0]}],
       "b":[{"node":"l-tip","offset":[0,0,0]}],
       "anchorA":true, "fraction":0.75, "compliance":0
    })"));
    auto seam = advanceSprings(rig, mesh, identity, compile(contact), {});
    fitted = rig.evaluate(mesh);
    check(seam.skinContacts == 2 && std::abs(fitted.matrices[0][3].x + .02f) < 1.e-5f &&
              std::abs(fitted.matrices[3][3].x - .04f) < 1.e-5f,
          "rigidRig orders anchored panels after applying external pressure");
    auto animated = contact;
    animated["reactions"] = Json::array();
    rejects([&] { compile(animated); }, "rigidRig pressure cannot alter animation tracks");
    contact["skinContacts"][0]["patch"] = true;
    rejects([&] { compile(contact); }, "rigidRig rejects chain-only sample flags");
    contact["skinContacts"][0].erase("patch");
    contact["bodies"][1]["mode"] = 2;
    rejects([&] { compile(contact); }, "rigidRig surface contacts require a translating driver");
    auto tiny = source;
    tiny["bodies"][1]["mass"] = .0001;
    tiny["bodies"][1]["size"] = {.001, .002, 0};
    auto miniature = advanceSprings(rig, mesh, identity, compile(tiny), {});
    check(miniature.reset && miniature.rigidBodies == 2 && std::isfinite(miniature.maxAngle),
          "rigidRig small accessory preserves a finite tensor");

    // Two actors share a profile. A proxy resize must not reuse the first
    // contact manifold just because a different actor installed the shape.
    auto obstacle = source;
    obstacle["joints"] = Json::array();
    auto environment = compile(obstacle);
    std::array<SpringObstacle3D, 1> scenery{SpringObstacle3D{{-.04f, -.30f, 0}, {.20f, .10f, .20f}}};
    SpringTick3D tick;
    tick.obstacles = scenery;
    for (int i = 0; i < 16; ++i)
        advanceSprings(rig, mesh, identity, environment, tick);
    branch = mesh;
    scenery[0] = SpringObstacle3D::cylinder({-.04f, -.31f, 0}, .10f, .15f);
    auto resized = advanceSprings(rig, mesh, identity, environment, tick);
    auto resumed = advanceSprings(rig, branch, identity, environment, tick);
    check(resized.obstacles && resized.obstacles == resumed.obstacles &&
              glm::distance(Vec3(rig.evaluate(branch).matrices[1][3]), Vec3(rig.evaluate(mesh).matrices[1][3])) <
                  1.e-6f,
          "rigidRig resumes a checkpoint across a scenery shape change");

    source["bodies"][1]["drag"] = 1;
    const auto damped = compile(source);
    advanceSprings(rig, mesh, identity, damped, {});
    advanceSprings(rig, mesh, identity, damped, {});
    check(std::abs(rig.evaluate(mesh).matrices[1][3].y + .18f + 2.f * 9.8f / (120 * 120)) < 1.e-6f,
          "rigidRig full drag retains both substeps of gravity");
    source["bodies"][1]["drag"] = .9;
    auto& joint = source["joints"][0];
    joint["minTravel"] = {0, 0.2, 0};
    joint["maxTravel"] = joint["minTravel"];
    source["warmup"] = 30;
    advanceSprings(rig, mesh, identity, compile(source), {});
    check(std::abs(rig.evaluate(mesh).matrices[1][3].y + .16f) < .001f,
          "rigidRig fixed nonzero anchor displacement survives point constraint optimization");
    source["bodies"][1]["mode"] = 2;
    advanceSprings(rig, mesh, identity, compile(source), {});
    auto mixed = rig.evaluate(mesh);
    check(std::abs(mixed.matrices[1][3].y + .18f) < 1.e-5f &&
              std::abs(mixed.matrices[3][3].y + .36f) < 1.e-5f,
          "rigidRig mode 2 preserves animated translation and grants only rotation");
    source["bodies"][1]["size"] = {.2, 1.4e-45, 0};
    check(advanceSprings(rig, mesh, identity, compile(source), {}).joints == 1,
          "rigidRig treats negligible capsule height as a sphere");
    source["bodies"][1]["group"] = 16;
    rejects([&] { compile(source); }, "rigidRig rejects out-of-range group");
}

void appendPoseTests() {
    using namespace animation;
    auto rig = ribbonRig();
    Mesh mesh;
    mesh.model = "assets/helper.glb";
    rig.addAppend(6, R"({"ifscapeAppend":{"source":"r-mid","turn":-1}})");
    rig.addAppend(4, R"({"ifscapeAppend":{"source":"l-mid","turn":0.5,"shift":0.25}})");
    rig.orderAppends();
    mesh.constraints.push_back({"rotate", "l-mid", Vec3(0, 0, 60)});
    const auto result = rig.evaluate(mesh);
    const auto& m = result.matrices;
    check(std::abs(m[4][0].y - .5f) < 1.e-5f && std::abs(m[6][0].y + .5f) < 1.e-5f &&
              std::abs(m[3][3].x - .13f) < 1.e-5f, "local append follows final IK, including reversed dependencies");
    auto pose = result;
    pose.matrices[1][3].x += .12f;
    pose.matrices[4] = glm::translate(Mat4(1), Vec3(.04f, -.18f, 0));
    rig.appendPose(pose, rig.hierarchy);
    check(std::abs(pose.matrices[4][3].x-.07f) < 1.e-5f, "local append uses rest-relative translations");
    PoseWorkspace work;
    Pose sockets;
    rig.evaluate(mesh, false, sockets, work, PoseOutput::Sockets);
    check(sockets.matrices == m, "socket and render poses use the same helper transforms");
    rejects([&] { rig.addAppend(0, R"({"ifscapeAppend":{"source":"r","turn":11}})"); }, "invalid append factor");
    rig.addAppend(1, R"({"ifscapeAppend":{"source":"body","turn":1}})");
    rejects([&] { rig.orderAppends(); }, "cyclic append dependency");
}

void springTests() {
    appendPoseTests();
    rigidRigTests();
    using namespace animation;
    auto rig = ribbonRig();
    Mesh mesh;
    mesh.model = "assets/ribbon.glb";
    const auto source = Json::parse(R"({
      "schema":"ifscape.spring/1","iterations":4,
      "groups":[
        {"chains":[{"nodes":["l-tip"],"tip":[0.03,-0.04,0]}],"gravity":0},
        {"chains":[["r","r-mid","r-tip"],["#2","l-mid","l-tip"]],
         "frequency":2,"damping":0.6,"limit":18,"stitch":0.7,"taper":1,"gravity":0}
      ]
    })");
    const auto compile = [&](const Json& profile) {
        return std::make_shared<const SpringProfile>(rig, mesh.model, profile);
    };
    const auto profile = compile(source);
    check(profile->links.size() == 5 && profile->stitches.size() == 2 && profile->links[2].parent == 1,
          "spring3D links sorted parent-first independently of author order");
    const auto bind = rig.evaluate(mesh);
    const Mat4 identity(1);
    SpringTick3D tick;
    auto report = advanceSprings(rig, mesh, identity, profile, tick);
    check(report.reset && report.joints == 5 && report.maxOffset < 1.e-5f, "spring3D at rest");
    auto copy = mesh;
    tick.wind = Vec3(6, 0, 0);
    for (int i = 0; i < 80; ++i)
        report = advanceSprings(rig, mesh, identity, profile, tick);
    const auto pose = rig.evaluate(mesh);
    const auto at = [&](size_t i) { return Vec3(pose.matrices[i][3]); };
    check(!report.reset && report.maxOffset > .015f && at(0).x > -.02f && at(3).x > .06f,
          "spring3D world wind moves both tips");
    for (size_t child : {0, 1, 3, 4}) {
        const auto v = at(child) - at(child + 1);
        check(std::abs(glm::length(v) - .18f) < .00001f && -v.y >= .18f * .951f,
              "spring3D segment length and cone");
    }
    check(std::abs(glm::distance(at(0), at(3)) - .08f) < .001f &&
              pose.matrices[6] == bind.matrices[6] && pose.palettes[0][1] == pose.matrices[1],
          "spring3D cross stitches preserve width and corrections reach the palette");
    check(rig.evaluate(mesh).matrices == pose.matrices && Spring3D::inspect(copy).maxOffset < 1.e-5f,
          "spring3D repeatable rendering and independent actor snapshots");
    Pose raw;
    PoseWorkspace scratch;
    rig.evaluate(mesh, false, raw, scratch, PoseOutput::SpringSource);
    check(raw.matrices == bind.matrices && raw.palettes.empty(), "spring3D source excludes last tick's swing");
    const auto previous = mesh.springs;
    tick.seconds = 0;
    advanceSprings(rig, mesh, identity, profile, tick);
    check(mesh.springs == previous, "paused spring3D does not advance");
    tick.seconds = 1.e-34f;
    auto shifted = identity;
    shifted[3].x = .05f;
    advanceSprings(rig, mesh, shifted, profile, tick);
    for (const auto& link : mesh.springs->joints)
        check(std::isfinite(glm::length(link.targetVelocity)) && std::isfinite(glm::length(link.velocity)),
              "spring3D bounded velocity on tiny time steps");
    tick = {};
    Mat4 moved(1);
    moved[3] = Vec4(3, 0, 0, 1);
    report = advanceSprings(rig, mesh, moved, profile, tick);
    check(report.reset && report.maxOffset < .00001f, "teleport clears previous acceleration");
    Spring3D::reset(mesh);
    check(!mesh.springs && rig.evaluate(mesh).matrices == bind.matrices, "spring3D reset restores authored pose");

    auto collision = source;
    collision["colliders"]["ball"] = {{"nodeA", "body"}, {"a", {-.06, -.18, .01}}, {"radius", .03}};
    collision["groups"][1]["collide"] = {"ball"};
    advanceSprings(rig, mesh, identity, compile(collision), tick);
    const Vec3 displaced(rig.evaluate(mesh).matrices[1][3]);
    check(glm::distance(displaced, Vec3(-.06f, -.18f, .01f)) >= .0295f,
          "spring3D animated sphere excludes an overlapping tip");
    for (const auto& joint : mesh.springs->joints)
        check(joint.velocity == Vec3(0), "spring3D initialization resolves contact without a launch impulse");
    collision["groups"][1]["stitch"] = 0;
    collision["substeps"] = 1;
    collision["colliders"]["ball"]["contactHalfLife"] = tick.seconds;
    for (const int iterations : {1, 4, 8}) {
        collision["iterations"] = iterations;
        advanceSprings(rig, mesh, identity, compile(collision), tick);
        const Vec3 soft(rig.evaluate(mesh).matrices[1][3]);
        const float gap = glm::distance(soft, Vec3(-.06f, -.18f, .01f));
        check(std::abs(gap - .02618f) < .0001f,
              "spring3D gentle contacts share a half-life across all projection iterations");
    }
    collision["colliders"]["ball"]["contactHalfLife"] = -.1;
    rejects([&] { compile(collision); }, "spring3D rejects negative contact half-lives");

    // A static wall and a round post, independent of the translated actor.
    const auto ribbonTip = compile(Json::parse(R"({
        "schema":"ifscape.spring/1","substeps":3,
        "groups":[{"chains":[["l","l-mid"]],"limit":45,"radius":0.01,"gravity":0}]
    })"));
    const auto tipWorld = [&] { return Vec3(moved * rig.evaluate(mesh).matrices[1][3]); };
    const Vec3 rest = Vec3(moved * bind.matrices[1][3]);
    const Vec3 normal(std::sin(glm::radians(35.f)), 0, std::cos(glm::radians(35.f)));
    SpringObstacle3D wall{rest - .042f * normal, {.24f, .17f, .1f}, 35};
    tick.obstacles = {&wall, 1};
    for (int i = 0; i < 60; ++i)
        report = advanceSprings(rig, mesh, moved, ribbonTip, tick);
    check(std::abs(glm::dot(tipWorld() - wall.center, normal) - .06f) < .00001f &&
              glm::length(glm::cross(Vec3(0, 1, 0), tipWorld() - rest - .018f * normal)) < .00001f &&
              report.rmsSpeed < .001f,
          "spring3D rests on the rotated face with tip clearance");
    moved[3].x -= .016f;
    advanceSprings(rig, mesh, moved, ribbonTip, tick);
    check(glm::dot(tipWorld() - wall.center, normal) >= .05999f, "spring3D obstacle stays in world space");
    moved[3].x += .016f;
    tick.reset = true;
    wall = SpringObstacle3D::cylinder(rest + Vec3(.06f, 0, 0), .08f, .2f);
    advanceSprings(rig, mesh, moved, ribbonTip, tick);
    check(std::abs(tipWorld().x - rest.x + .03f) < .00001f, "spring3D cylinder radial contact");
    wall = SpringObstacle3D::cylinder(rest - Vec3(0, .1f, 0), .16f, .2f);
    advanceSprings(rig, mesh, moved, ribbonTip, tick);
    check(std::abs(tipWorld().y - rest.y - .01f) < .00001f &&
              std::abs(glm::distance(tipWorld(), rest + Vec3(0, .18f, 0)) - .18f) < .00001f,
          "spring3D head-on cap contact retains length");
    wall.size.y = 0;
    rejects([&] { advanceSprings(rig, mesh, moved, ribbonTip, tick); }, "spring3D rejects flat obstacles");
    std::vector<SpringObstacle3D> many(SpringTick3D::maxObstacles + 1);
    tick.obstacles = many;
    rejects([&] { advanceSprings(rig, mesh, moved, ribbonTip, tick); }, "spring3D rejects oversized obstacle sets");
    tick = {};

    const auto layers = Json::parse(R"({
        "schema":"ifscape.spring/1", "iterations":5,
        "groups":[
          {"chains":[["l","l-mid","l-tip"]], "bend":1, "gravity":0, "flutter":0.7,
           "rootRadius":0.003, "radius":0.017, "windScale":2, "drag":4, "frequency":1.8},
          {"chains":[["r","r-mid","r-tip"]], "gravity":0, "windScale":0}
        ]
    })");
    const auto hair = compile(layers);
    check(hair->links[0].radius == .003f && hair->links[1].radius == .017f, "spring3D graduated radius");
    report = advanceSprings(rig, mesh, identity, hair, tick);
    check(report.reset && report.rmsSpeed == 0 && report.maxOffset < .00001f,
          "spring3D flutter has no energy without relative flow");
    auto control = mesh;
    tick.wind = {.9f, 0, 0};
    float transverse = 0;
    for (int i = 0; i < 20; ++i) {
        report = advanceSprings(rig, mesh, identity, hair, tick);
        advanceSprings(rig, control, identity, hair, tick);
        transverse = std::max(transverse, std::abs(mesh.springs->joints[1].offset.z));
    }
    auto strand = rig.evaluate(mesh);
    const Vec3 root = strand.matrices[2][3], mid = strand.matrices[1][3], end = strand.matrices[0][3];
    check(report.rmsSpeed > .001f && transverse > .001f && strand.matrices == rig.evaluate(control).matrices,
          "spring3D repeatable transverse motion under steady flow");
    check(glm::length((mid - root) - (end - mid)) < .001f, "spring3D bend keeps the authored curvature");

    Rig ribbon;
    Json chain = Json::array();
    for (int i = 0; i <= 18; ++i) {
        auto& node = ribbon.nodes.emplace_back();
        node.parent = i - 1;
        ribbon.parents.push_back(i - 1);
        node.translation = Vec3(0, -.044f, -.016f);
        chain.push_back("#" + std::to_string(i));
    }
    ribbon.hierarchy.build(ribbon.nodes);
    auto ribbonData = Json::parse(R"({
        "schema":"ifscape.spring/1","substeps":3,"iterations":2,
        "groups":[{"bend":0.06,"taper":1.2,"frequency":1.3,"damping":0.44,"drag":3,"limit":38}]
    })");
    ribbonData["groups"][0]["chains"] = Json::array({chain});
    const auto tail = std::make_shared<const SpringProfile>(ribbon, mesh.model, ribbonData);
    tick.wind = {1, 0, 0};
    for (int i = 0; i < 240; ++i)
        report = advanceSprings(ribbon, mesh, identity, tail, tick);
    check(report.maxOffset > .015f && report.maxOffset < .08f && report.rmsSpeed < .001f,
          "spring3D a long ribbon settles without runaway bend feedback");

    auto sparse = layers;
    sparse["groups"][0]["chains"] = Json::parse(R"([["l","l-tip"]])");
    const auto guides = compile(sparse);
    for (int i = 0; i < 24; ++i)
        advanceSprings(rig, mesh, identity, guides, tick);
    const auto coiffure = rig.evaluate(mesh);
    const Vec3 helper = coiffure.matrices[1][3], tip = coiffure.matrices[0][3];
    check(tip.x > root.x + .013f && glm::length((helper - root) - (tip - helper)) < 1.e-5f,
          "spring3D helper between two selected guides shares the driven motion");
    sparse["groups"][1]["chains"].push_back(Json::parse(R"(["l-mid","l-tip"])"));
    rejects([&] { compile(sparse); }, "spring3D may not skip another driver");

    auto filter = layers;
    filter["groups"][0]["velocityHalfLife"] = 1.0 / 60;
    const auto cushioned = compile(filter);
    advanceSprings(rig, mesh, identity, cushioned, tick);
    advanceSprings(rig, mesh, shifted, cushioned, tick);
    const auto& joints = mesh.springs->joints;
    check(std::abs(joints.front().targetVelocity.x - 1.5f) < .001f &&
              std::abs(joints.back().targetVelocity.x - 3.f) < .001f,
          "spring3D per-group velocity filtering softens one-frame impulses");

    auto overlap = layers;
    overlap["groups"][0].update(Json::parse(R"({"bend":0,"flutter":0})"));
    const auto inner = compile(overlap);
    overlap["separations"] = Json::parse(R"([{"a":"l-mid","b":"r-mid","fraction":0.75}])");
    const auto outer = compile(overlap);
    tick.wind = {4, 0, 0};
    for (int i = 0; i < 60; ++i) {
        advanceSprings(rig, control, identity, inner, tick);
        report = advanceSprings(rig, mesh, identity, outer, tick);
    }
    const auto gap = [&](const Pose& p) { return p.matrices[3][3].x - p.matrices[0][3].x; };
    check(gap(rig.evaluate(control)) < 0 && gap(rig.evaluate(mesh)) > .059f && report.separations == 1,
          "spring3D opposing layers keep their signed clearance");
    for (const auto pair : {R"({"a":"l","b":"#2"})", R"({"a":"r-mid","b":"#1"})", R"({"a":"l","b":"body"})",
                            R"({"a":"l","b":"r","fraction":1.2})"}) {
        auto invalid = overlap;
        invalid["separations"].push_back(Json::parse(pair));
        rejects([&] { compile(invalid); }, "spring3D rejects invalid or duplicate layer pair");
    }

    auto mounts = Json::parse(R"({
        "schema":"ifscape.spring/1","substeps":3,
        "mounts":[{"node":"l","center":[0,0,0.06],"frequency":[4,5,6],"angle":[0,10,0],
                   "travel":[0.015,0,0],"velocityHalfLife":0.01},
                  {"node":"r","frame":[0,90,0],"travel":[0,0,0.02],"inertia":0}],
        "couplings":[{"a":"l","b":"r","frequency":4}]
    })");
    tick = {};
    const auto compliant = compile(mounts);
    advanceSprings(rig, mesh, identity, compliant, tick);
    report = advanceSprings(rig, mesh, shifted, compliant, tick);
    const auto massPose = rig.evaluate(mesh);
    check(report.joints == 0 && report.mounts == 2 && !report.reset && report.rmsSpeed > 0 &&
              report.maxAngle > .1f && report.maxAngle <= 10.001f && report.maxShift <= .02001f,
          "spring3D mounts respond to base acceleration with independent travel and torque");
    check(massPose.matrices[2][3].x < -.041f && massPose.matrices[5][3].x < .04f &&
              glm::length(Vec3(massPose.matrices[0][3] - massPose.matrices[2][3]) - Vec3(0, -.36f, 0)) < 1.e-5f &&
              massPose.palettes[0][0] == massPose.matrices[0],
          "spring3D differential coupling and mounted descendants use the same corrected skin");
    const auto snapshot = mesh.springs;
    tick.seconds = 0;
    advanceSprings(rig, mesh, identity, compliant, tick);
    check(mesh.springs == snapshot, "spring3D paused mount preserves history");
    tick = {};
    for (int step = 0; step < 100; ++step)
        report = advanceSprings(rig, mesh, shifted, compliant, tick);
    check(report.maxShift < .00001f && report.maxAngle < .001f && report.rmsSpeed < .0001f,
          "spring3D mounts recover without accumulating static bias");
    tick.seconds = 1.e-34f;
    advanceSprings(rig, mesh, identity, compliant, tick);
    check(std::isfinite(mesh.springs->report.rmsSpeed), "spring3D tiny compliant step stays finite");
    tick = {};
    report = advanceSprings(rig, mesh, moved, compliant, tick);
    check(report.reset && report.maxAngle == 0 && report.maxShift == 0, "spring3D teleport resets mounts");

    auto mixed = mounts;
    mixed["groups"] = Json::parse(R"([{"chains":[["l-mid","l-tip"]],"gravity":0}])");
    mixed["colliders"]["mounted"] = {{"nodeA", "r-tip"}, {"radius", .01}};
    const auto carried = compile(mixed);
    advanceSprings(rig, mesh, identity, carried, tick);
    advanceSprings(rig, mesh, shifted, carried, tick);
    const auto carriedPose = rig.evaluate(mesh);
    check(glm::distance(mesh.springs->colliders[0].a, Vec3(carriedPose.matrices[3][3])) < 1.e-6f &&
              glm::distance(mesh.springs->joints[0].pivot, Vec3(carriedPose.matrices[1][3])) < 1.e-6f &&
              mesh.springs->colliders[0].a.x < .04f, "spring3D cloth roots and capsules track mounts on this tick");
    for (const auto patch : {R"({"node":"l-mid"})", R"({"node":"l"})", R"({"node":"body","travel":-1})",
                              R"({"node":"body","frequency":[1,0,1]})", R"({"node":"body","angle":91})"}) {
        auto invalid = mixed;
        invalid["mounts"].push_back(Json::parse(patch));
        rejects([&] { compile(invalid); }, "spring3D rejects invalid mounts");
    }
    auto duplicatePair = mixed;
    duplicatePair["couplings"].push_back(Json::parse(R"({"a":"r","b":"#2"})"));
    rejects([&] { compile(duplicatePair); }, "spring3D rejects duplicate couplings by resolved indices");

    const auto cloth = Json::parse(R"({
        "schema":"ifscape.spring/1","groups":[{"chains":[["r","r-mid","r-tip"],["l","l-mid","l-tip"]],
        "gravity":0,"drag":0,"frequency":2,"viscosity":15,
        "fabric":{"stretch":0.02,"shear":0.1,"pressure":1.1}}]
    })");
    const auto sewn = compile(cloth);
    check(sewn->stitches.size() == 6 && sewn->stitches[1].anchored && sewn->stitches[2].anchored &&
              !sewn->stitches[4].anchored && !sewn->stitches[5].anchored,
          "spring3D both bias directions per quad including the fixed top edge");
    tick.wind = Vec3(4, 0, 0);
    report = advanceSprings(rig, mesh, identity, sewn, tick);
    check(report.maxOffset < 1.e-6f, "spring3D tangential air produces no pressure");
    tick.wind = Vec3(0, 0, 4);
    for (int step = 0; step < 90; ++step)
        report = advanceSprings(rig, mesh, identity, sewn, tick);
    const auto sheet = rig.evaluate(mesh);
    check(sheet.matrices[0][3].z > .03f && report.maxOffset < .20f && report.rmsSpeed < .01f &&
              std::abs(glm::distance(sheet.matrices[0][3], sheet.matrices[3][3]) - .08f) < .001f,
          "spring3D normal pressure lifts a sewn panel and settles");

    // A narrow sphere fits between both columns and both rows. Even the
    // midpoints of the vertical edges have a full radius of clearance.
    auto panel = cloth;
    panel["colliders"]["pin"] = {{"nodeA", "body"}, {"a", {0, -.27, -.004}}, {"radius", .017},
                                     {"contactHalfLife", .006}};
    auto& panelGroup = panel["groups"][0];
    panelGroup["edgeContact"] = true;
    panelGroup["collide"] = {"pin"};
    tick = {};
    advanceSprings(rig, mesh, identity, compile(panel), tick);
    check(mesh.springs->report.maxOffset < 1.e-6f, "spring3D edge samples miss an interior contact");
    panelGroup["fabric"]["collide"] = {"pin"};
    rejects([&] { compile(panel); }, "spring3D no double projection of one obstacle on a panel");
    panelGroup.erase("collide");
    panelGroup["bend"] = {.02, .01};
    panelGroup["fabric"]["stretch"] = {.005, .03};
    const auto woven = compile(panel);
    report = advanceSprings(rig, mesh, identity, woven, tick);
    const auto wrapped = rig.evaluate(mesh);
    check(woven->panels.size() == 2 && report.surfaceContacts > 0 && report.contacts == 0 &&
              wrapped.matrices[1][3].z + wrapped.matrices[0][3].z > .004f &&
              wrapped.matrices[4][3].z + wrapped.matrices[3][3].z > .004f,
          "spring3D interior contact drives corners on both sides of a panel");
    for (const auto patch : {R"({"stretch":[1]})", R"({"shear":[0]})", R"({"stretch":-1})",
                              R"({"collide":["unknown"]})"}) {
        auto invalid = panel;
        invalid["groups"][0]["fabric"].update(Json::parse(patch));
        rejects([&] { compile(invalid); }, "spring3D invalid fabric compliance, row count or contact");
    }

    auto edge = Json::parse(R"({
        "schema":"ifscape.spring/1",
        "colliders":{"bar":{"nodeA":"body","a":[-0.045,-0.27,0],"radius":0.018,"friction":0.2}},
        "groups":[{"chains":[["l","l-mid","l-tip"]],"gravity":0,"collide":["bar"],"edgeContact":true}]
    })");
    tick = {};
    advanceSprings(rig, mesh, identity, compile(edge), tick);
    const auto segment = rig.evaluate(mesh);
    check(segment.matrices[0][3].x > -.03f && segment.matrices[1][3].x > -.03f,
          "spring3D mid-segment contact moves both ends past a narrow obstacle");
    edge["colliders"]["bar"]["inside"] = "l";
    edge["colliders"]["bar"]["insideOffset"] = {-.1, -.27, 0};
    advanceSprings(rig, mesh, identity, compile(edge), tick);
    check(rig.evaluate(mesh).matrices[0][3].x < -.05f, "spring3D directed contact restores the intended side");

    moved[0][0] = 2;
    rejects([&] { advanceSprings(rig, mesh, moved, profile, tick); }, "nonuniform spring3D actors rejected");
    for (const auto patch : {R"({"closed":true})", R"({"taper":5})", R"({"collide":["missing"]})",
                              R"({"flutter":-1})", R"({"bend":1.5})", R"({"rootRadius":-1})", R"({"velocityHalfLife":-1})",
                              R"({"chains":[["l","r-mid"]]})", R"({"chains":[["l","l-mid"],["l","l-mid"]]})"}) {
        auto invalid = source;
        invalid["groups"][1].update(Json::parse(patch));
        rejects([&] { compile(invalid); }, "spring3D rejects invalid chain topology or parameters");
    }
}
