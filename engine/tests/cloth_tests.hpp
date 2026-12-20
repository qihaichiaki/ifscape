// Verify geometric invariants without a renderer, including a rotation-only
// half-turn and a capsule that travels farther than its diameter in one step.
void clothTests() {
    const auto panel = [] {
        cloth::Solver s;
        s.rest = {{-.5f, 0, 0}, {.5f, 0, 0}, {-.5f, 1, 0}, {.5f, 1, 0}};
        s.faces = {{0, 1, 3}, {0, 3, 2}};
        return s;
    };
    auto s = panel();
    Cloth3D input;
    input.gravity = 0;
    input.drag = 0;
    input.follow = 1;
    cloth::Anchor mount;
    mount.origin = {32000, 16000, -30000};
    const auto step = [&](float h = 1.f / 60) { s.move(input, mount, {}, 1, h); };
    step(0);
    check(std::abs(double(s.inspect({}).at("mass")) - .18) < 1.e-6, "cloth rest area mass");
    mount.basis = glm::mat3(Vec3(-1, 0, 0), Vec3(0, 1, 0), Vec3(0, 0, -1));
    step();
    for (size_t i = 0; i < s.points.size(); ++i)
        check(glm::length(s.points[i].at - mount.basis * s.rest[i]) < .00001f, "cloth half turn retains frame");
    mount.origin.x += 20;
    step();
    check(s.inspect({}).at("resets") == 1 && s.inspect({}).at("peakSpeed") == 0, "cloth teleport clears momentum");
    s = panel();
    mount = cloth::Anchor{};
    mount.obstacles.push_back({Vec3(-.5f, 0, -.3f), Vec3(.5f, 0, -.3f), .1f});
    input.substeps = 1;
    step(0);
    mount.obstacles[0].a.z = mount.obstacles[0].b.z = .3f;
    step();
    check(s.points.front().at.z > .4079f && s.points[1].at.z > .4079f, "cloth resists fast capsule");
    s = panel();
    mount.obstacles.clear();
    s.faces.push_back({0, 1, 3});
    rejects([&] { step(0); }, "duplicate cloth triangles");
    s = panel();
    s.rest.insert(s.rest.end(), {{0, -1, 0}, {1, -1, 0}, {0, -2, 0}});
    s.faces.push_back({4, 5, 6});
    rejects([&] { step(0); }, "unpinned island");
    s = panel();
    s.faces[0][2] = 1;
    rejects([&] { step(0); }, "zero area cloth triangle");
    input.substeps = 16;
    input.iterations = 5;
    rejects([&] { input.validate(); }, "cloth step budget");
}
