// Included in the core test namespace.
void mesh3DTests() {
    using Shape = Capsule3D;
    const Vec3 up(0, 1, 0), east(1, 0, 0);
    const auto close = [](float a, float b) { return std::abs(a - b) < .0002f; };
    World world;
    world.name = "Quarry";
    auto& floor = world.create("floor");
    auto& b = floor.body3d.emplace();
    b.shape = "mesh";
    b.model = "@blocks";
    b.category = 8;
    Physics physics;
    Collision3D query(physics);
    rejects([&] { physics.sync(world); }, "reject unresolved procedural mesh before creating bodies");
    rejects([&] { world.defineCollisionMesh("@blocks", {{{0, 0, 0}}, {{0, 0, 1}}}); },
            "reject invalid triangle indices");
    rejects([&] { world.defineCollisionMesh("@blocks", {{{0, 0, 0}}, {{0, 0, 0}}}); }, "reject collapsed surface");
    CollisionMesh3D flat;
    flat.vertices = {{-5, 0, -5}, {-5, 0, 5}, {5, 0, 5}, {5, 0, -5}, {5, 0, 5}, {100, 50, 100}};
    flat.materials = {"stone", "oak"};
    flat.faces = {{0, 1, 2}, {0, 0, 0}, {0, 4, 3, 1}};
    world.defineCollisionMesh("@blocks", flat);
    const auto cooked = world.collisionMesh(floor);
    check(cooked->vertices.size() == 4 && cooked->faces.size() == 2 && cooked->discarded == 1,
          "weld split UVs, compact unreferenced vertices and maintain material slots");
    b.type = "dynamic";
    rejects([&] { physics.sync(world); }, "no moving concave body");
    b.type = "static";
    floor.scale.y = 0;
    rejects([&] { physics.sync(world); }, "no collapsed collision axis");
    floor.scale = {1, 1, 1};
    physics.sync(world);
    auto ray = physics.raycast({2, 5, 0}, -up, 10);
    check(ray && ray->triangle == 1 && ray->material == "oak" && close(ray->distance, 5) && ray->normal.y > .99f,
          "triangle ray reports the original material through a UV seam");
    ray = physics.raycast({-1, -5, 0}, up, 10);
    check(ray && ray->triangle == 0 && ray->normal.y < -.99f, "two-sided raycast against bottom");
    for (const float x : {-5.f, 0.f, 5.f}) {
        for (const float z : {-5.f, 0.f, 5.f}) {
            const auto boundary = physics.raycast({x, 3, z}, -up, 5);
            check(boundary && close(boundary->distance, 3),
                  "parallel ray on an AABB face, edge or vertex includes the boundary");
        }
    }
    check(!physics.raycast({-5.001f, 3, 0}, -up, 6), "parallel ray outside a slab misses");
    const auto probe = Shape::standing({2, 4, 0}, .25f, 1.6f);
    const auto hit = query.sweep(probe, -up * 2000.f);
    check(hit && hit->triangle == 1 && hit->material == "oak" && close(hit->distance, 4) && hit->normal == up,
          "standing capsule cannot tunnel through a single-sided floor");
    check(!query.sweep(probe, -up * 10.f, {"", 4}) && !query.sweep(probe, -up * 10.f, {"floor"}),
          "collision mesh query filters");
    const auto flush = Shape::standing({-4, 0, 0}, .35f, 1.8f);
    check(!query.sweep(flush, east * 8.f) && !query.sweep(flush, up) && query.sweep(flush, -up),
          "flush feet slide across a flat diagonal without catching");
    const auto seam = query.overlap(Shape::sphere({0, .2f, 0}, .3f));
    check(seam.size() == 1 && seam[0].triangle == 0 && close(seam[0].depth, .1f) && seam[0].normal == up,
          "a shared edge reports exactly one deterministic surface per body");
    const auto side = query.sweep(Shape::sphere({7, .3f, 0}, .5f), -east * 10.f);
    check(side && close(side->distance, 1.6f) && close(side->normal.x, .8f) && close(side->normal.y, .6f),
          "round the exposed edge");
    const auto corner = query.sweep(Shape::sphere({7, 0, 7}, .5f), {-5, 0, -5});
    check(corner && close(corner->distance, std::sqrt(8.f) - .5f) && corner->point == Vec3(5, 0, 5),
          "exposed vertex contact");
    {
        // Compare both sides, seams, narrow edge grazes and diagonal
        // approaches against the independent non-batched cast path.
        ParticleContacts batch(query, 8, {}, {});
        for (float sign : {-1.f, 1.f}) {
            for (int i = -56; i <= 56; ++i) {
                const Vec3 start(i * .1f, sign * .51f, (i % 3 == 0 ? i * .1f : 4.97f));
                const Vec3 end = start + Vec3(.023f, -1.4f * sign, .018f);
                auto reference = query.sweep(Shape::sphere(start, .23f), end - start);
                const auto hits = batch.query(start, end, .23f);
                check(hits.size() == size_t(reference.has_value()), "particle batch finds same finite triangle");
                if (reference) {
                    const auto depth = (1 - reference->fraction) * glm::dot(start - end, reference->normal);
                    check(close(hits[0].depth, depth) && glm::length(reference->normal - hits[0].normal) < .0002f,
                          "particle plane and rounded edge projection match sphere sweep");
                }
            }
        }
    }
    const auto flip = query.trace({{-1, 2, 0}, {1, 3, 0}, .2f}, {{-1, 4, 0}, {1, -5, 0}, .6f});
    check(flip && close(flip->fraction, 2.8f / 8.4f) && flip->triangle == 1 && flip->normal == up,
          "trace independent endpoint displacement and changing radius");
    const auto piercing = query.overlap({{2, -.2f, 0}, {2, .7f, 0}, .25f});
    check(piercing.size() == 1 && close(piercing[0].depth, .45f) && piercing[0].normal == up,
          "penetration depth includes the portion of the capsule axis below the plane");
    auto& copy = world.create("other");
    copy.body3d = b;
    copy.position = {0, 2, 0};
    physics.sync(world);
    auto all = query.sweepAll(probe, -up * 10.f);
    check(all.size() == 2 && all[0].id == "other" && all[1].id == "floor", "one mesh serves multiple bodies");
    copy.scale = {-.75f, 1, 1};
    physics.sync(world);
    Json resources;
    physics.describeMeshes(world, resources);
    const auto& stats = resources.at("collision");
    check(stats.at("trees") == 1 && stats.at("shapes") == 2 && stats.at("instances") == 2,
          "reflections share the native collision tree");
    const auto reflected = query.trace(Shape::sphere({-2, 5, 0}, .1f), Shape::sphere({-2, 0, 0}, .3f));
    check(reflected && reflected->id == "other" && reflected->material == "oak" && reflected->triangle == 1 &&
              close(reflected->fraction, 2.9f / 5.2f) && reflected->normal.y > .99f,
          "deforming probe keeps original triangle identity through mirrored scale");
    copy.body3d->sensor = true;
    copy.scale = {.75f, 1, 1};
    physics.sync(world);
    const auto sensed = query.sweepAll(probe, -up * 10.f, {"", 8, QueryMode::sensors});
    check(sensed.size() == 1 && sensed[0].id == "other" && sensed[0].sensor &&
              physics.raycast({2, 5, 0}, -up, 10)->id == "floor",
          "sensor and scaled instances");
    world.destroy("other");
    auto& marble = world.create("marble");
    marble.position = {-.7f, 2, 0};
    auto& ball = marble.body3d.emplace();
    ball.type = "dynamic";
    ball.shape = "sphere";
    ball.size = Vec3(1);
    std::vector<Contact> pairs;
    for (int i = 0; i < 120; ++i)
        physics.step(world, pairs);
    check(!pairs.empty() && pairs[0].a == "floor" && pairs[0].b == "marble" && std::abs(marble.position.y - .5f) < .04f,
          "a dynamic rigid body settles on the same surface");
    world.destroy("marble");
    floor.position = {-3, 2, 0};
    floor.rotation.y = 90;
    floor.scale = {-2, 1, .5f};
    b.localOffset = {0, 0, 3};
    physics.sync(world);
    ray = physics.raycast({0, 4, 7}, -up, 5);
    check(ray && ray->material == "oak" && close(ray->point.y, 2) && !physics.raycast({4, 4, 0}, -up, 5),
          "mirrored nonuniform scale and rotated offset in metres");
    Navigation3D nav;
    nav.bake(world);
    check(nav.path({0, 2, -7}, {0, 2, 7}).status == NavStatus3D::ready, "navigation uses mirrored collision geometry");
    floor.position = floor.rotation = b.localOffset = Vec3(0);
    floor.scale = Vec3(1);
    CollisionMesh3D slope;
    slope.vertices = {{-8, 0, -3}, {-8, 0, 3}, {0, 0, 3}, {0, 0, -3}, {8, 2, -3}, {8, 2, 3}};
    slope.faces = {{0, 1, 2}, {2, 3, 0}, {3, 2, 5}, {5, 4, 3}};
    world.defineCollisionMesh("@blocks", slope);
    physics.sync(world);
    check(cooked != world.collisionMesh(floor), "replace the surface without changing the body id");
    Character3D hero;
    hero.feet = {-5, 0, 0};
    for (int i = 0; i < 110; ++i) {
        hero.step(query, {{1, 0}});
        check(hero.grounded() && !hero.stuck && hero.floorId == "floor", "continuous grounding on a triangulated ramp");
    }
    check(hero.feet.x > 5 && std::abs(hero.feet.y - hero.feet.x * .25f) < .025f && hero.floorNormal.x < -.2f,
          "walk from a flat seam up a slope");
    nav.bake(world);
    check(nav.path({-6, 0, 0}, {6, 1.5f, 0}).status == NavStatus3D::ready, "navigation climbs the playable ramp");
    world.destroy("floor");
    physics.sync(world);
    check(physics.count() == 0 && !query.sweep(probe, -up * 100.f), "last mesh instance retires safely");
}
