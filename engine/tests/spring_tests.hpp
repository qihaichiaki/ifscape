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

    moved[0][0] = 2;
    rejects([&] { advanceSprings(rig, mesh, moved, profile, tick); }, "nonuniform spring3D actors rejected");
    for (const auto patch : {R"({"closed":true})", R"({"taper":5})", R"({"collide":["missing"]})",
                              R"({"chains":[["l","r-mid"]]})", R"({"chains":[["l","l-mid"],["l","l-mid"]]})"}) {
        auto invalid = source;
        invalid["groups"][1].update(Json::parse(patch));
        rejects([&] { compile(invalid); }, "spring3D rejects invalid chain topology or parameters");
    }
}
