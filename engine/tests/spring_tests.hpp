// Two short strands with reversed node indices and a separately authored
// terminal ornament. No external skeleton, renderer or simulation time.
void springTests() {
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
