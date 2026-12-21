// Included in the core test namespace.
void buoyancy3DTests() {
    Ocean sea;
    sea.height = 1.25f;
    sea.waveHeight = 0;
    Hull3D hull;
    hull.mass = 250;
    hull.draft = .25f;
    const Vec2 center(3, 7);
    Buoyancy3D boat;
    boat.step(sea, 0, center, 0, hull);
    check(boat.ready && boat.pose == Vec3(0, sea.height, 0) && boat.rate == Vec3(0),
          "floating initially at the equilibrium waterline");
    for (float yaw : {0.f, 90.f, -90.f, 180.f, 46.f, 89.99f}) {
        const float angle = glm::radians(yaw);
        const Vec2 x{std::cos(angle), -std::sin(angle)}, z{-x.y, x.x};
        for (Vec2 p : {Vec2(.5f, 1.25f), Vec2(-.5f, 0), Vec2(0, -.5f), Vec2(0)}) {
            const DeckLoad3D load{center + x * p.x + z * p.y, 50};
            Buoyancy3D dock;
            dock.step(sea, 0, center, yaw, hull, std::span(&load, 1));
            const auto pitch = p.y * .2f / hull.stability.x, roll = -p.x * .2f / hull.stability.y;
            const Vec3 expected(glm::degrees(pitch), 1.20f, glm::degrees(roll));
            check(glm::distance(dock.pose, expected) < .0001f, "eccentric deck load and displacement");
            Transform transform;
            transform.rotation = dock.rotation(yaw);
            const auto projected = Vec3(transform.matrix() * Vec4(0, 1, 0, 0));
            const auto horizontal = -x * std::sin(roll) + z * (std::cos(roll) * std::sin(pitch));
            const Vec3 normal(horizontal.x, std::cos(roll) * std::cos(pitch), horizontal.y);
            check(glm::distance(projected, normal) < .00001f, "transform follows local trim and heel");
        }
    }
    const DeckLoad3D landing{center + Vec2(.48f, .7f), 50, 100};
    boat.step(sea, dt, center, 0, hull, std::span(&landing, 1));
    check(boat.rate.x > 0 && boat.rate.z < 0 && boat.rate.y < -.39f, "impulse sets initial rates once");
    const std::array<DeckLoad3D, 2> feet{{{center + Vec2(.42f, 1), 25}, {center - Vec2(.42f, 1), 25}}};
    for (int i = 2; i < 480; ++i)
        boat.step(sea, i * dt, center, 0, hull, feet);
    check(glm::distance(boat.pose, Vec3(0, 1.2f, 0)) < .0001f && glm::length(boat.rate) < .0001f,
          "symmetric passengers settle without residual heel");
    hull.damping = Vec3(1);
    hull.limit = 8;
    const DeckLoad3D edge{center + Vec2(1, 1), 1500, 20000};
    boat.step(sea, 9, center, 0, hull, std::span(&edge, 1));
    check(glm::distance(boat.pose, Vec3(8, 1, -8)) < .0001f && boat.rate == Vec3(0),
          "travel limits also stop outward angular and linear speed");
    sea.pools.push_back({Vec3(center.x, 2.5f, center.y), Vec2(.45f), 0});
    boat.step(sea, 10, center, 0, hull);
    check(boat.pool == 1 && boat.pose == Vec3(0, 2.5f, 0), "a narrow independent pool does not mix in the sea");
    boat.step(sea, 11, center + Vec2(.6f, 0), 0, hull);
    check(boat.pool == 0 && boat.pose == Vec3(0, 1.25f, 0), "no phantom force next to a higher pool");
    sea.pools.clear();
    sea.waveHeight = .2f;
    Buoyancy3D wave;
    wave.step(sea, 11.2, center, 0, hull);
    auto later = wave;
    later.ready = false;
    later.step(sea, 11.202, center, 0, hull);
    check(glm::length(wave.rate) > .01f && glm::distance(wave.rate, (later.pose - wave.pose) / .002f) < .08f,
          "initial rate follows the sampled moving water plane");
    const std::array<DeckLoad3D, 17> crowd{};
    rejects([&] { boat.step(sea, 1, center, 0, hull, crowd); }, "too many loads");
    const DeckLoad3D invalid{center, std::numeric_limits<float>::quiet_NaN()};
    rejects([&] { boat.step(sea, 1, center, 0, hull, std::span(&invalid, 1)); }, "invalid passenger");
    hull.damping.y = 1.1f;
    rejects([&] { boat.step(sea, 1, center, 0, hull); }, "invalid damping");
    hull.damping.y = .4f;
    hull.size.x = 0;
    rejects([&] { boat.step(sea, 1, center, 0, hull); }, "invalid beam");
}
