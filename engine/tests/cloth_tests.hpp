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
    check(s.inspect({}).at("stretch") > .07f, "unrestricted cloth follows the collider");
    s = panel();
    input.strainLimit = .04f;
    mount.obstacles[0].a.z = mount.obstacles[0].b.z = -.3f;
    step(0);
    mount.obstacles[0].a.z = mount.obstacles[0].b.z = .3f;
    step();
    check(s.inspect({}).at("stretch") <= .041f && s.points[2].at.z == 0, "strain pass respects pin and edge length");
    input.strainLimit = 0;
    s = panel();
    mount.obstacles.clear();
    const auto slab = [](float offset) {
        cloth::Hull h;
        Mat4 joint(1);
        joint[3].z = offset;
        h.begin(joint);
        for (float x : {-.6f, .6f})
            for (float y : {-.1f, .1f})
                for (float z : {-.02f, .02f})
                    h.add({x, y, z});
        return h;
    };
    mount.hulls.push_back(slab(-.3f));
    step(0);
    mount.hulls[0] = slab(.3f);
    step();
    check(std::abs(s.points[0].at.z - .328f) < .00001f && std::abs(s.points[1].at.z - .328f) < .00001f,
          "cloth resists a convex body moving 15 widths in one step");
    check(s.points[2].at.z == 0 && s.points[3].at.z == 0, "swept cloth hull preserves pins");
    cloth::HullStep motion;
    cloth::HullStep::Contact contact;
    motion.prepare(slab(0), slab(0), 0, 1, Vec3(0), input.thickness);
    check(motion.project({-2, 0, -.3f}, {.8f, 0, .1f}, true, contact), "crossing survives slab clipping");
    check(!motion.project({-2, 0, -.3f}, {.8f, 0, -.1f}, true, contact), "grazing path outside cloth hull");
    check(!motion.project({0, 0, -.028f}, {0, 0, -.5f}, true, contact),
          "cloth hull does not pull separating points back");
    check(!motion.project({-2, 0, -.02f}, {0, 0, .3f}, true, contact), "disjoint crossing intervals miss a hull");
    input.hulls = {{"wrist", "wrist"}};
    rejects([&] { input.validate(); }, "duplicate hull joint");
    input.hulls.clear();
    s = panel();
    mount.hulls.clear();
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
