#pragma once

std::array<Foot3D, 2> actorLegs() {
    const auto leg = [](std::string side) {
        return Foot3D{"thigh_" + side,   "calf_" + side,    "foot_" + side,     "ball_" + side,
                      {0, .006f, .117f}, {0, .181f, .013f}, {0, .064f, -.015f}, .049f};
    };
    return {leg("l"), leg("r")};
}

// Exercise the same 65-joint rig, sole points and synchronized motion profile
// as the third-person template. Omit intermediate pose reads to simulate a
// 15 Hz display while the controller and IK still advance at 60 Hz.
void footLockReplay(Context& c) {
    auto& entity = c.world.create("probe");
    auto& mesh = entity.mesh.emplace();
    mesh.model = "assets/models/actor.glb";
    const AnimationPlayer3D gait(c, mesh.model, c.readJson("assets/gait.motion.json"));
    auto legs = actorLegs();
    enum Course { Level, Blend, Uphill, Downhill, CrossSlope, UpSteps, DownSteps, Accelerate, Turn };
    struct Result {
        double slide = 0, gap = 0;
        float peakTurn = 0;
        int intervals = 0;
        std::vector<Vec3> displayed;
    };
    const auto run = [&](Course course, bool lock, int interval, bool align = false, float releaseTime = 0) {
        const auto ground = [&](Vec2 p) -> float {
            if (course == Uphill || course == Downhill)
                return p.y * (course == Uphill ? .24f : -.24f);
            if (course == CrossSlope)
                return p.x * .30f + p.y * .13f;
            if (course == UpSteps || course == DownSteps)
                return std::floor(p.y / .43f) * (course == UpSteps ? .13f : -.13f);
            return 0;
        };
        Footing3D fit;
        FootingTuning3D tuning;
        tuning.maxShift = .11f;
        tuning.releaseTime = releaseTime;
        tuning.maxDrop = .09f;
        tuning.maxLift = .26f;
        Vec2 position{0};
        double phase = 0;
        std::array<Vec2, 2> previous{};
        std::array<Vec3, 2> heading{};
        std::array<bool, 2> held{};
        Result result;
        for (int tick = 0; tick < 240; ++tick) {
            const auto speed = course == Blend ? 3.422146
                               : course == Accelerate
                                   ? std::clamp(std::min(tick % 120 - 6, 90 - tick % 120) * .35, 0., 5.862572)
                                   : .98172;
            const auto yaw =
                course == Turn ? std::clamp(float(tick % 110 - 40) * 12.f, 0.f, 165.f) + 165.f * (tick / 110) : 0;
            const double distance = speed / 60;
            position += Vec2(std::sin(glm::radians(yaw)), std::cos(glm::radians(yaw))) * float(distance);
            entity.position = {position.x, ground(position), position.y};
            entity.rotation.y = yaw;
            mesh.constraints.clear();
            phase = gait.step(mesh, {.phase = phase, .speed = speed, .distance = distance}).phase;
            const float stride = glm::mix(.4f, .13f, glm::smoothstep(.98172f, 2.153f, float(speed)));
            std::array<FootPose3D, 2> raw;
            std::array<bool, 2> support;
            for (size_t i = 0; i < 2; ++i) {
                const auto u = float(std::fmod(phase + .5 * i, 1.));
                legs[i].align =
                    align ? std::max(1 - glm::smoothstep(stride, stride + .08f, u), glm::smoothstep(.92f, 1.f, u)) : 0;
                raw[i] = legs[i].sample(c, "probe");
                support[i] = speed > .05 && u < stride;
                if (lock && speed > .05)
                    raw[i].plant = 1 - glm::smoothstep(stride, stride + .055f, u);
            }
            fit.solve(c.world.matrix("probe"), raw, ground, tuning);
            mesh.constraints = fit.constraints;
            entity.position.y -= fit.drop;
            if (tick % interval)
                continue;
            for (size_t i = 0; i < 2; ++i) {
                const auto pose = legs[i].sample(c, "probe");
                const auto ball = pose.ball;
                const auto axis = glm::normalize(ball - pose.heel);
                if (tick)
                    result.peakTurn = std::max(
                        result.peakTurn, glm::degrees(std::acos(std::clamp(glm::dot(heading[i], axis), -1.f, 1.f))));
                heading[i] = axis;
                const Vec2 point{ball.x, ball.z};
                check(ball.y > ground(point) - .002f, "applied reach keeps the ball clear of the support surface");
                if (tick % 4 == 0)
                    result.displayed.push_back(ball);
                if (support[i] && held[i]) {
                    result.slide += glm::length(point - previous[i]);
                    result.gap += std::abs(ball.y - ground(point));
                    ++result.intervals;
                }
                previous[i] = point;
                held[i] = support[i];
            }
        }
        return result;
    };
    for (auto course : {Level, Blend, Uphill, Downhill, CrossSlope, UpSteps, DownSteps, Accelerate, Turn}) {
        const auto free = run(course, false, 1);
        const auto planted = run(course, true, 1);
        check(free.intervals > 20 && free.intervals == planted.intervals && free.slide > .005,
              "measure actual support intervals on both paths");
        check(planted.slide < free.slide * (course >= Accelerate ? .8 : .05),
              "plant reduces slip on level ground, ramps, steps and during changes of speed or heading");
        const auto aligned = run(course, true, 1, true);
        if (course == Level || course == Blend || course == Accelerate || course == Uphill || course == DownSteps) {
            const auto released = run(course, true, 1, true, .14f);
            check(released.intervals == free.intervals && released.slide < free.slide,
                  "easing the swing preserves support on a second rig and varying terrain");
        }
        if (course == Uphill || course == Downhill || course == CrossSlope) {
            check(aligned.gap < planted.gap * .2 && aligned.slide < .001,
                  "pitch and roll around the planted ball reduce sole clearance without adding sliding");
            check(aligned.peakTurn < planted.peakTurn + 1.f,
                  "a pre-contact ease avoids snapping the ankle onto a slope");
        } else {
            check(aligned.displayed == planted.displayed,
                  "flat treads and abrupt vertical risers do not tilt an ankle");
        }
        const auto sparse = run(course, true, 4, true);
        check(sparse.displayed == aligned.displayed, "render cadence cannot feed back into the fixed-step solver");
    }
    c.world.destroy("probe");
}
