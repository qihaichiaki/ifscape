// Included in the core test namespace.
void footing3DTests() {
    Footing3D fit;
    FootPose3D boot{"ankle",{0,.92f,0},{0,.49f,.16f},{0,.08f,0},
                    {0,0,-.068f},{0,0,.135f},{0,0,.208f},{.052f,0,0},{}};
    const auto flat=[](Vec2)->std::optional<float> { return 0.f; };
    const auto solve=[&](const FootPose3D& foot,const Footing3D::Ground& ground,Mat4 model=Mat4(1)) {
        fit.solve(model,std::span(&foot,1),ground);
    };
    const auto target=[&]() {
        check(fit.constraints.size()==1,"expected one foot correction");
        const auto& reach=fit.constraints.front();
        check(reach.type=="reach" && reach.node=="ankle" && reach.preserveRotation,"foot preserves toe roll");
        return reach.target;
    };
    const auto near=[](Vec3 a,Vec3 b) { return glm::length(a-b)<.000025f; };

    auto f=boot;
    solve(f,flat);
    check(fit.constraints.empty() && fit.drop==0,"level contact keeps original animation");
    f.clearance = .056f;
    solve(f, flat);
    check(near(target(), f.joint + Vec3(0, .056f, 0)), "swing gap keeps long boots off the ground");
    f.clearance = 0;
    f.tip.y=-.039f;
    solve(f,flat);
    check(near(target(),f.joint+Vec3(0,.039f,0)),"independent toe can correct a raised heel");
    {
        // A short shin and a long boot. At the lip, simply raising the
        // entire sole folds the knee through 180 degrees for one frame.
        FootPose3D shortLeg{"ankle",           {0, .478f, 0},      {0, .338f, .18f},
                            {0, .313f, .02f},  {0, .239f, -.144f}, {0, .13f, .049f},
                            {0, .135f, .242f}, {.04f, 0, 0},       {}};
        shortLeg.clearance = .06f;
        solve(shortLeg, [](Vec2 p) -> std::optional<float> { return p.y > .2f ? .22f : 0.f; });
        check(fit.constraints.size() == 2, "compressed swing shares lift with boot pitch");
        const auto& pitch = fit.constraints[0];
        const auto& reach = fit.constraints[1];
        check(pitch.type == "rotate" && pitch.node == "ankle" && pitch.target.x < 0 && pitch.target.x >= -25 &&
                  reach.type == "reach" && reach.node == "ankle" && reach.preserveRotation,
              "pitch before the reach, preserving orientation");
        const auto angle = glm::radians(pitch.target.x);
        const auto tip = shortLeg.tip - shortLeg.joint;
        const auto height = reach.target.y + std::cos(angle) * tip.y - std::sin(angle) * tip.z;
        check(height >= .2199f && glm::distance(shortLeg.hip, reach.target) > .085f,
              "a swinging toe clears the lip without collapsing the knee");
    }
    f=boot;
    f.side.y=-.022f;
    solve(f,flat);
    check(near(target(),f.joint+Vec3(0,.022f,0)),"rolled sole tests both edges");
    f=boot;
    for (auto p:{&f.joint,&f.heel,&f.ball,&f.tip}) p->y+=.17f;
    solve(f,flat);
    check(fit.constraints.empty() && fit.drop==0,"airborne foot retains authored clearance");
    f.clearance = .056f;
    solve(f, flat);
    check(fit.constraints.empty(), "swing gap does not add lift to an airborne foot");
    f.clearance = 0;
    const auto rise = [](Vec2 p) -> std::optional<float> { return .16f + .3f * p.y; };
    solve(f, rise);
    const float ground = *rise({0, f.tip.z});
    check(f.tip.y + target().y - f.joint.y > ground + .045f, "a swinging toe clears the rising slope behind a runner");
    solve(boot, rise);
    check(near(target(), boot.joint + Vec3(0, ground, 0)), "swing clearance fades out at contact");

    f = boot;
    f.heel.y = .045f;
    const auto tread = [](Vec2 p) -> std::optional<float> { return p.y < -.015f ? 0.f : -.18f; };
    solve(f, tread);
    check(fit.constraints.empty(), "a lifted heel keeps its authored pose without an explicit plant");
    f.plant = 1;
    solve(f, tread);
    const float rimHeight = f.heel.y * (1 - (-.015f - f.heel.z) / (f.ball.z - f.heel.z));
    const float gap = target().y - f.joint.y + rimHeight;
    check(gap >= -.0001f && gap < .002f, "bearing heel touches the upper tread with the toe over the edge");
    solve(f, [](Vec2 p) -> std::optional<float> {
        if (p.y > -.05f && p.y < .08f)
            return {};
        return p.y < -.015f ? 0.f : -.18f;
    });
    check(fit.constraints.empty(), "missing ground under the rim keeps the whole-sole bound");
    {
        auto corner = boot;
        corner.heel.y = .10f;
        corner.side.z = .002f;
        corner.clearance = .012f;
        corner.plant = .23f;
        FootingTuning3D descend;
        descend.velocity = {0, 0, 1};
        auto crossing = [&](bool hole = false) {
            fit = {};
            fit.solve(
                Mat4(1), std::span(&corner, 1),
                [&](Vec2 p) -> std::optional<float> {
                    if (hole && std::abs(p.y - corner.heel.z) < .0001f)
                        return {};
                    return p.y < -.069f ? .27f : 0.f;
                },
                descend);
            return target();
        };
        check(near(crossing(), corner.joint + Vec3(0, .012f, .002f)),
              "a releasing heel cannot pull the whole foot back to the previous step by one corner");
        check(crossing(true).y > .3f, "a heel over a hole keeps the whole-sole bound");
        corner.plant = 1;
        check(crossing().y > .3f, "a bearing foot does not slide off a narrow ledge");
    }
    fit.locks.clear();

    Mat4 m(1);
    m[0]={0,0,-2,0}; m[1]={0,2,0,0}; m[2]={2,0,0,0}; m[3]={3,1,-4,1};
    f=boot;
    for (auto p:{&f.hip,&f.knee,&f.joint,&f.heel,&f.ball,&f.tip}) *p=Vec3(m*Vec4(*p,1));
    f.side=Vec3(m*Vec4(f.side,0));
    solve(f,[](Vec2)->std::optional<float>{ return 1.1f; },m);
    check(near(target(),{0,.13f,0}),"world contact to scaled model target");

    f=boot;
    f.hip.y=.97f; f.knee={0,.514f,.029f};
    const auto lower=[](Vec2)->std::optional<float>{ return -.114f; };
    solve(f,lower);
    check(fit.drop>0 && fit.drop<=.02501f,"visual root has a finite fall rate");
    for (int i=0;i<15;++i) solve(f,lower);
    check(fit.drop>.10f && fit.drop<=.12f,"straight leg lowers the visual, not the physics body");
    {
        Footing3D fresh;
        FootingTuning3D tuning;
        const Footing3D::Ground missing = [](Vec2) -> std::optional<float> { return {}; };
        const auto tick = [&](const Footing3D::Ground& sample) {
            fresh.solve(Mat4(1), std::span(&f, 1), sample, tuning);
        };
        tick(missing);
        check(!fresh.placed && fresh.drop == 0, "a missing spawn surface leaves placement pending");
        tick(lower);
        check(fresh.placed && std::abs(fresh.drop - fit.drop) < .0001f,
              "the first real stance starts at the converged support height");
        const float start = fresh.drop;
        tick(flat);
        check(std::abs(fresh.drop - start + .025f) < .0001f, "a following step still limits the root rise rate");
        tick(missing);
        tick(lower);
        check(fresh.placed && fresh.drop > 0 && fresh.drop <= .02501f,
              "a brief gap between surfaces cannot trigger a new placement");
        fresh = {};
        tuning.maxDrop = .043f;
        tick(lower);
        check(fresh.drop == tuning.maxDrop, "an explicit reset snaps within the configured travel limit");
        fresh = {};
        tuning.airborne = true;
        tick(missing);
        check(fresh.placed && fresh.drop == 0, "an actor entering in the air starts at the animation height");
        tuning.airborne = false;
        tick(lower);
        check(fresh.drop > 0 && fresh.drop <= .02501f, "the first landing does not snap to the ground");
        fresh = {};
        tuning.dropSpeed = 0;
        tick(lower);
        check(fresh.placed && fresh.drop == 0, "zero drop speed also disables the initial correction");
    }
    solve(f,[](Vec2)->std::optional<float>{ return {}; });
    check(fit.constraints.empty() && fit.drop==0,"missing terrain releases both corrections");

    // The same cut across a rotated stair should produce a rotated placement.
    f=boot;
    f.stride=FootStride3D{{0,.07f},{0,1.44f},0};
    const auto stairs=[](Vec2 p)->std::optional<float>{ return p.y>=.113f?.148f:0; };
    solve(f,stairs);
    const auto stair=target();
    check(stair.z>.181f && stair.z<.22f && std::abs(stair.y-.228f)<.0001f,
          "sole slides onto the next tread before landing");
    for (auto p:{&f.hip,&f.knee,&f.joint,&f.heel,&f.ball,&f.tip,&f.side}) std::swap(p->x,p->z);
    f.stride=FootStride3D{{.07f,0},{1.44f,0},0};
    solve(f,[](Vec2 p)->std::optional<float>{return p.x>=.113f?.148f:0;});
    check(near(target(),{stair.z,stair.y,stair.x}),"the stair has no preferred world axis");
    solve(f,[](Vec2 p)->std::optional<float>{ return .28f*p.x; });
    check(std::abs(target().x)<.00001f,"a continuous ramp does not move the step sideways");

    f=boot;
    f.stride=FootStride3D{{0,-.7f},{0,.9f},.5f};
    const auto next=[](Vec2 p)->std::optional<float>{ return p.y>.295f?.15f:0.f; };
    solve(f,next);
    check(target().y>f.joint.y+.08f,"swing clears a riser before the tip hits it");
    f.stride->swing = .02f;
    solve(f, next);
    check(fit.constraints.empty() || target().y < f.joint.y + .009f, "a new swing does not pop to full lift");
    f.stride->swing = .93f;
    solve(f, next);
    check(target().y > f.joint.y + .08f, "keep the last riser clear until the approaching foot is on top");
    f.stride->to.y = .1f;
    f.stride->swing = .98f;
    solve(f, next);
    check(fit.constraints.empty() || target().y < f.joint.y + .006f, "ignore the tread beyond the planned landing");
    f.stride->to.y = .25f;
    solve(f, next);
    check(fit.locks.size() == 1 && fit.locks[0].swing && target().z > .019f && target().z < .021f,
          "rate-limit a change of landing tread during swing");
    // A horizontal advance on the last swing frame must not become a lock.
    f = boot;
    f.plant = 1;
    for (auto* p : {&f.hip, &f.knee, &f.joint, &f.heel, &f.ball, &f.tip})
        p->x += .09f;
    solve(f, flat);
    check(fit.locks.size() == 1 && !fit.locks[0].swing && fit.constraints.empty(),
          "touchdown anchors the current ball instead of the last airborne one");
    fit = {};
    f = boot;
    f.stride = FootStride3D{{0, .07f}, {0, 1.44f}, 0, .07f};
    solve(f, [](Vec2 p) -> std::optional<float> { return p.y >= .24f ? .16f : 0.f; });
    check(target().z < -.04f && target().z > -.06f, "reserve space at a riser for the changing shoe pitch");
    f.stride.reset();
    solve(f,next);
    check(fit.constraints.empty(),"no predicted stride leaves distant obstacles alone");
    {
        FootingTuning3D tuning;
        tuning.treadAxis = {0, -1};
        Footing3D stopped;
        auto shoe = boot;
        shoe.plant = 1;
        const auto standing = [&](const Footing3D::Ground& floor) {
            stopped.solve(Mat4(1), std::span(&shoe, 1), floor, tuning);
            return stopped.locks.at(0).shift;
        };
        const auto lip = [](Vec2 p) -> std::optional<float> { return p.y > .18f ? .16f : 0.f; };
        for (int i = 0; i < 5; ++i)
            standing(lip);
        const auto inset = stopped.locks.at(0).shift;
        check(inset.y < -.035f && inset.y > -.048f && inset.x == 0,
              "braking supports the full boot on a single tread");
        check(glm::distance(standing(lip), inset) < .0001f, "a resting heel keeps the same tread");
        stopped = {};
        check(standing([](Vec2 p) -> std::optional<float> { return .38f * p.y; }) == Vec2(0),
              "a continuous ramp has no tread correction");
        stopped = {};
        check(standing([](Vec2 p) -> std::optional<float> {
                  return p.y < -.14f || p.y > .30f ? .28f : (p.y < .11f ? 0.f : .15f);
              }) == Vec2(0),
              "leave narrow neighbouring treads alone if neither accommodates the shoe");
        stopped = {};
        standing([](Vec2) -> std::optional<float> { return .16f; });
        standing(flat);
        check(stopped.constraints.back().target.y > shoe.joint.y + .11f,
              "a lost stair edge does not slam the heel into the lower tread");
        for (int i = 0; i < 8; ++i)
            standing(flat);
        check(stopped.constraints.empty(), "an interrupted swing settles fully");
        tuning.airborne = true;
        stopped = {};
        const auto approaching = standing(lip);
        check(approaching.y < -.01f && stopped.locks.front().swing && stopped.drop == 0,
              "an airborne approach can clear a tread without planting");
        for (int i = 0; i < 5; ++i)
            standing(flat);
        check(!stopped.locks.front().lift && stopped.constraints.empty(),
              "clear air has no vertical correction to release on touchdown");
        stopped = {};
        for (auto* p : {&shoe.hip, &shoe.knee, &shoe.joint, &shoe.heel, &shoe.ball, &shoe.tip})
            p->y += .4f;
        check(standing(lip) == Vec2(0) && stopped.constraints.empty(),
              "distant ground cannot steer an airborne shoe");
    }

    FootingTuning3D moving;
    moving.velocity = {0, 0, 3};
    auto swing = boot;
    for (auto* p : {&swing.joint, &swing.heel, &swing.ball, &swing.tip})
        p->y += .05f;
    fit.solve(Mat4(1), std::span(&swing, 1), next, moving);
    const auto forecast = target();
    check(forecast.y > swing.joint.y + .06f && forecast.z == swing.joint.z,
          "velocity predicts an imminent riser without retargeting the horizontal stride");
    fit.solve(Mat4(1), std::span(&swing, 1), [](Vec2 p) -> std::optional<float> {
        return p.y > .47f ? .30f : (p.y > .295f ? .15f : 0.f);
    }, moving);
    check(near(target(), forecast), "another step in the same sweep cannot obscure the first riser");
    swing.plant = 1;
    fit.solve(Mat4(1), std::span(&swing, 1), next, moving);
    check(fit.constraints.empty(), "the next riser cannot lift a planted foot early");
    swing.plant = 0;
    const auto risingPlane = [](Vec2 p) -> std::optional<float> { return p.y * .25f; };
    solve(swing, risingPlane);
    const auto pitched = target();
    fit.solve(Mat4(1), std::span(&swing, 1), risingPlane, moving);
    check(near(target(), pitched), "a continuous slope cannot act as an upcoming riser");
    {
        const auto closeRiser = [](Vec2 p) -> std::optional<float> { return p.y > .209f ? .15f : 0.f; };
        fit.solve(Mat4(1), std::span(&swing, 1), closeRiser, moving);
        check(target().y > swing.joint.y + .08f, "retain clearance for a riser just beyond the shoe");

        auto returning = boot;
        returning.align = returning.plant = 1;
        const auto slope = [](Vec2 p) -> std::optional<float> { return -.02f - .4f * p.y; };
        const auto uphill = [&](float velocity) {
            Footing3D stance;
            FootingTuning3D tuning;
            tuning.velocity.z = velocity;
            stance.solve(Mat4(1), std::span(&returning, 1), slope, tuning);
            check(stance.constraints.size() == 2, "the inclined shoe needs alignment and reach");
            return stance.constraints.back().target;
        };
        check(near(uphill(-.32f), uphill(0)), "a higher heel on the same plane cannot lift the planted ball");
    }

    auto roll = boot;
    roll.heel.y = .17f;
    roll.ball.y = .04f;
    roll.tip.y = .034f;
    const auto lip = [](Vec2 p) -> std::optional<float> { return p.y < -.025f ? .21f : 0; };
    fit.solve(Mat4(1), std::span(&roll, 1), lip, moving);
    const auto over = target();
    check(over.y > roll.joint.y + .06f && over.y < roll.joint.y + .08f,
          "a rolling heel clears the lip without raising the whole shoe to the high tread");

    const auto above=[](Vec2)->std::optional<float>{ return .48f; };
    solve(f,above);
    check(fit.constraints.empty(),"ignore overhead geometry");
    FootingTuning3D band;
    band.floorOffset=.48f;
    f=boot;
    for (auto p:{&f.hip,&f.knee,&f.joint,&f.heel,&f.ball,&f.tip}) p->y+=.48f;
    fit.solve(Mat4(1),std::span(&f,1),above,band);
    check(fit.constraints.empty(),"offset floor reference");
    f=boot;
    f.tip.y=-.09f;
    band={};
    band.maxLift=.032f;
    fit.solve(Mat4(1),std::span(&f,1),flat,band);
    check(near(target(),f.joint+Vec3(0,.032f,0)),"limit local lift for deeply buried boots");

    f=boot;
    f.stride=FootStride3D{{0,.07f},{0,1.44f},0};
    const auto rejected=[&](auto action) {
        try { action(); }
        catch (const std::invalid_argument&) { return true; }
        return false;
    };
    check(rejected([&] { solve(f,flat,Mat4(0)); }),"reject singular footing frame");
    moving.velocity.x = INFINITY;
    check(rejected([&] { fit.solve(Mat4(1), std::span(&boot, 1), flat, moving); }),
          "reject non-finite footing velocity");
    check(rejected([&] { solve(f,[](Vec2)->std::optional<float>{return INFINITY;}); }),
          "reject non-finite ground heights");
    f.stride->margin = -.01f;
    check(rejected([&] { solve(f, flat); }), "reject negative stair margin");
    f.stride->margin = 0;
    f.stride->swing=1.01f;
    check(rejected([&] { solve(f,flat); }),"reject invalid step progress");
    check(rejected([&] {
        const std::array both{boot,boot};
        fit.solve(Mat4(1),both,flat);
    }),"two contacts may not fight over an ankle");

    f = boot;
    f.plant = 1;
    solve(f, flat);
    check(fit.locks.size() == 1 && fit.locks[0].position == Vec2{0, boot.ball.z} && fit.constraints.empty(),
          "first stance captures the ball without moving the foot");
    f.ball.x = .014f;
    solve(f, flat);
    check(near(target(), f.joint - Vec3(.014f, 0, 0)), "preserve the planted ball through a toe roll");
    f.plant = .5f;
    solve(f, flat);
    check(near(target(), f.joint - Vec3(.007f, 0, 0)), "partial lock blends back into the authored foot");
    f.plant = 1;
    f.ball.x += .15f;
    solve(f, flat);
    check(near(target(), f.joint - Vec3(.027f, 0, 0)), "cap a sudden correction to lockSpeed times the fixed step");
    f.plant = 0;
    f.ball.x += .25f;
    solve(f, flat);
    check(near(target(), f.joint - Vec3(.007f, 0, 0)), "a fast swing releases the correction at a bounded speed");
    solve(f, flat);
    check(fit.locks.empty() && fit.constraints.empty(), "released lock carries no state into the next step");

    // A short leg and a long boot can strand a perfectly valid world-space
    // lock in mid-air as the body turns. Only release the unreachable part.
    {
        auto shortLeg = boot;
        shortLeg.plant = 1;
        shortLeg.hip.y = .4f;
        shortLeg.knee = {0, .225f, .04f};
        shortLeg.joint.y = .05f;
        shortLeg.side.x = .018f;
        FootingTuning3D settings;
        settings.maxDrop = 0;
        settings.lockSpeed = 20;
        const auto turn = [&](const Footing3D::Ground& sample, float scale = 1, float shift = .18f) {
            fit = {};
            fit.locks.push_back({"ankle", {shift, shortLeg.ball.z}, {shift, 0}});
            Mat4 model(1);
            model[0].x = scale;
            fit.solve(model, std::span(&shortLeg, 1), sample, settings);
            check(fit.locks.size() == 1, "preserve the shortened contact");
            return target();
        };
        const float radius = glm::distance(shortLeg.hip, shortLeg.knee) + glm::distance(shortLeg.knee, shortLeg.joint) -
                             2 * settings.softness;
        const float side = std::sqrt(radius * radius - .35f * .35f);
        check(near(turn(flat), Vec3(side, .05f, 0)) && std::abs(fit.locks.front().position.x - side) < .00001f,
              "keep the farthest grounded lock within reach");
        check(std::abs(turn(flat, 1, .084f).x - .084f) < .00001f,
              "a few millimetres of extension error must not cost a centimetre of slide");
        check(std::abs(turn(lower).x - .18f) < .00001f,
              "keep the contact if the entire segment lies beyond the extended leg");
        check(near(turn(flat, .5f), Vec3(side, .05f, 0)) && std::abs(fit.locks.front().shift.x - side * .5f) < .00001f,
              "measure reach in model space and keep the new anchor in world space");
        const auto ledge = [](Vec2 p) -> std::optional<float> { return p.x < .12f ? .06f : 0.f; };
        check(near(turn(ledge), Vec3(side, .11f, 0)), "a relaxed lock samples the new tread height");
        const auto edge = [](Vec2 p) -> std::optional<float> {
            if (p.x < .12f)
                return {};
            return 0.f;
        };
        check(std::abs(turn(edge).x - .18f) < .00001f, "never move an existing contact into empty space");
        settings.lockSpeed = .6f;
        check(std::abs(turn(flat).x - .17f) < .00001f, "release a strained leg at the configured lock speed");
        fit = {};
    }

    FootingTuning3D flight;
    flight.airborne = true;
    flight.nearPlant = 1;
    f = boot;
    f.plant = 1;
    fit.locks.push_back({f.ankle, {.10f, f.ball.z}, {.10f, 0}});
    fit.drop = .08f;
    const auto miss = [](Vec2) -> std::optional<float> { return {}; };
    for (int i = 1; i < 5; ++i) {
        fit.solve(Mat4(1), std::span(&f, 1), miss, flight);
        check(near(target(), f.joint + Vec3(.10f - .02f * i, 0, 0)) && fit.drop == 0,
              "lift-off releases the stance at lockSpeed beyond the reach of ground rays");
    }
    fit.solve(Mat4(1), std::span(&f, 1), lower, flight);
    check(fit.locks.empty() && fit.constraints.empty(), "no planting or dangling toward a lower floor during flight");
    fit.solve(Mat4(1), std::span(&f, 1), stairs, flight);
    check(fit.locks.empty() && target().y > f.joint.y + .14f, "an airborne toe can still clear the next obstacle");

    {
        auto step = boot;
        step.ball.y = .018f;
        FootingTuning3D settings;
        settings.nearPlant = 1;
        Footing3D leg;
        const auto solveLeg = [&] { leg.solve(Mat4(1), std::span(&step, 1), flat, settings); };
        solveLeg();
        check(leg.locks.empty(), "a descending forefoot cannot grab the floor a frame early");
        step.ball.y = .003f;
        solveLeg();
        check(leg.locks.size() == 1, "intercept the actual contact");
        settings.nearPlant = 0;
        settings.releaseTime = .15f;
        settings.lockSpeed = 4;
        leg.locks[0].shift = {.1f, 0};
        for (int tick = 1; tick <= 9; ++tick) {
            solveLeg();
            const float t = 3.88972f * tick / 9;
            check(leg.locks.size() == 1 && leg.locks[0].swing &&
                      std::abs(leg.locks[0].shift.x - .1f * (1 + t) * std::exp(-t)) < 1.e-5f,
                  "release the correction at the specified time without holding the ball");
        }
        for (int i = 0; i < 36; ++i)
            solveLeg();
        check(leg.locks.empty(), "quiet swings retire the correction");
        step.plant = 1;
        solveLeg();
        step.ball.x -= .01f;
        solveLeg();
        check(std::abs(leg.locks.at(0).shiftVelocity.x - .6f) < 1.e-5f, "measure rate on support");
        leg.carry({}, {}, 90);
        check(glm::distance(leg.locks.at(0).shiftVelocity, Vec2(0, -.6f)) < 1.e-5f,
              "moving support rotates release velocity without translating it");
        step.plant = 0;
        settings.airborne = true;
        leg.solve(Mat4(1), std::span(&step, 1), miss, settings);
        check(leg.locks.at(0).shift.y < -.01f, "keep launch velocity when taking off over empty space");
        settings.releaseTime = -dt;
        rejects(solveLeg, "negative footing release time");
        settings.releaseTime = 0;
        leg.locks[0].shiftVelocity.x = NAN;
        rejects(solveLeg, "invalid footing shift velocity");
    }

    band = {};
    band.nearPlant = 1;
    f = boot;
    int nearCasts = 0;
    const auto nearGround = [&](Vec2) -> std::optional<float> {
        ++nearCasts;
        return 0.f;
    };
    fit.solve(Mat4(1), std::span(&f, 1), nearGround, band);
    check(fit.locks.size() == 1 && nearCasts == 6, "near-floor stance needs no extra ground rays");
    f.ball.x = .014f;
    f.ball.y = .018f;
    f.heel.y = .06f;
    fit.solve(Mat4(1), std::span(&f, 1), nearGround, band);
    check(near(target(), f.joint - Vec3(.007f, 0, 0)), "the final toe lift releases smoothly after an early marker");
    f.ball.y = .04f;
    fit.solve(Mat4(1), std::span(&f, 1), nearGround, band);
    check(fit.locks.empty(), "a lifted forefoot releases its inferred stance");
    f = boot;
    f.ball.y = .065f;
    f.tip.y = .09f;
    fit.solve(Mat4(1), std::span(&f, 1), nearGround, band);
    check(fit.locks.empty(), "a descending heel cannot catch the ankle before stance");
    const auto settle = [&](const Footing3D::Ground& sample) {
        fit = {};
        fit.solve(Mat4(1), std::span(&boot, 1), sample, band);
    };
    settle(nearGround);
    f.heel.x += .011f;
    f.ball.x += .026f;
    f.ball.z -= .01f;
    fit.solve(Mat4(1), std::span(&f, 1), nearGround, band);
    check(near(target(), f.joint - Vec3(.011f, 0, 0)) && fit.locks.size() == 1 && fit.locks.front().heel &&
              glm::distance(*fit.locks.front().heel, Vec2(0, boot.heel.z)) < .00001f && nearCasts == 36,
          "a backward roll holds the heel, releases the lifted forefoot and reuses the six probes");
    f.clearance = .05f;
    fit.solve(Mat4(1), std::span(&f, 1), nearGround, band);
    check(fit.locks.empty(), "swing clearance releases an inferred heel stance");
    f.clearance = 0;
    settle(flat);
    f.ball.z = boot.ball.z;
    f.ball.x = -.009f;
    f.plant = 1;
    fit.solve(Mat4(1), std::span(&f, 1), flat, band);
    check(near(target(), f.joint + Vec3(.009f, 0, 0)), "explicit full weight on the ball wins over the heel");
    settle(flat);
    f.plant = .5f;
    fit.solve(Mat4(1), std::span(&f, 1), flat, band);
    check(near(target(), f.joint - Vec3(.001f, 0, 0)), "a releasing ball shares the contact with the lower heel");
    f.plant = 0;
    settle([](Vec2 p) -> std::optional<float> { return p.y < 0 ? std::nullopt : std::optional{0.f}; });
    check(fit.locks.size() == 1 && !fit.locks.front().heel, "the heel cannot anchor over a missing tread");
    fit.solve(Mat4(1), std::span(&f, 1), flat, band);
    check(fit.locks.empty(), "reappearing ground cannot invent an earlier heel position");
    settle([](Vec2 p) -> std::optional<float> { return p.y < 0 ? 0.f : .06f; });
    check(fit.locks.size() == 1 && !fit.locks.front().heel,
          "an upper tread lifting the shoe prevents a lock over the lower tread");
    band.toeRoll = 1;
    settle(flat);
    f = boot;
    f.heel.y = .06f;
    f.ball.y = .022f;
    f.ball.x += .010f;
    f.tip.x += .004f;
    fit.solve(Mat4(1), std::span(&f, 1), flat, band);
    check(near(target(), f.joint - Vec3(.004f, 0, 0)) && fit.locks.size() == 1 && fit.locks.front().tip &&
              glm::distance(*fit.locks.front().tip, Vec2(0, boot.tip.z)) < .00001f,
          "lifting the heel transfers a loaded forefoot onto the tip through yaw");
    f.clearance = .05f;
    fit.solve(Mat4(1), std::span(&f, 1), flat, band);
    check(fit.locks.empty(), "toe roll respects swing clearance");
    settle([](Vec2 p) -> std::optional<float> { return p.y > .17f ? std::nullopt : std::optional{0.f}; });
    check(fit.locks.size() == 1 && !fit.locks.front().tip, "a toe over empty space cannot take over a stance");
    settle([](Vec2 p) -> std::optional<float> { return p.y > .17f ? -.08f : 0.f; });
    check(fit.locks.size() == 1 && !fit.locks.front().tip, "a toe dangling above a lower tread is not grounded");
    band.toeRoll = NAN;
    rejects([&] { settle(flat); }, "invalid toe roll");
    band.toeRoll = 0;
    fit = {};
    band.nearPlant = 1.1f;
    check(rejected([&] { fit.solve(Mat4(1), std::span(&f, 1), flat, band); }), "reject an out-of-range nearPlant");

    // A pivot leaves a world-space contact behind. Preserve its lengthwise
    // correction and let just the inward part go on a turned, mirrored rig.
    const auto turnLock = [&](float hip, float ankle, float inward, float width) {
        Mat4 model(1);
        model[0] = {0, 0, 1, 0};
        model[2] = {1, 0, 0, 0};
        model[3] = {2, 0, -1, 1};
        auto foot = boot;
        foot.plant = 1;
        for (auto* p : {&foot.hip, &foot.knee, &foot.joint, &foot.heel, &foot.ball, &foot.tip}) {
            p->x = p == &foot.hip ? hip : ankle;
            *p = Vec3(model * Vec4(*p, 1));
        }
        Footing3D pivot;
        pivot.locks.push_back({foot.ankle, {foot.ball.x + .04f, foot.ball.z + inward}});
        FootingTuning3D settings;
        settings.lockSpeed = 20;
        settings.minStance = width;
        pivot.solve(model, std::span(&foot, 1), flat, settings);
        check(pivot.locks.size() == 1 && std::abs(pivot.locks[0].shift.x - .04f) < .00001f,
              "turns preserve longitudinal lock correction");
        return pivot.locks[0].shift.y;
    };
    check(std::abs(turnLock(.1f, .12f, -.18f, .14f) + .05f) < .00001f &&
              std::abs(turnLock(-.1f, -.12f, .18f, .14f) - .05f) < .00001f,
          "ankles release at both stance margins");
    check(std::abs(turnLock(.1f, .02f, -.08f, .14f)) < .00001f &&
              std::abs(turnLock(.1f, .02f, .02f, .14f) - .02f) < .00001f,
          "narrow authored poses can still open");
    check(std::abs(turnLock(.1f, .12f, -.18f, 0) + .18f) < .00001f, "default lock has no stance constraint");
    rejects([&] { turnLock(.1f, .12f, -.18f, -.01f); }, "reject negative minStance");

    f = boot;
    f.plant = 1;
    Footing3D pair;
    {
        Footing3D planted;
        planted.locks.push_back({"ankle", {3.25f, 1.5f}, {.06f, -.04f}, Vec2(3.25f, 1.3f)});
        planted.locks.front().tip = Vec2(3.25f, 1.6f);
        planted.carry({3, 0, 1}, {.2f, .1f, -.3f}, 90);
        auto& lock = planted.locks.front();
        check(glm::distance(lock.position, Vec2(3.7f, .45f)) < .00001f &&
                  glm::distance(*lock.heel, Vec2(3.5f, .45f)) < .00001f &&
                  glm::distance(*lock.tip, Vec2(3.8f, .45f)) < .00001f &&
                  glm::distance(lock.shift, Vec2(-.04f, -.06f)) < .00001f,
              "support rotates a planted position around previous feet and rotates its correction as a vector");
        planted.carry({3.2f, .1f, .7f}, {-.2f, -.1f, .3f}, -90);
        check(glm::distance(lock.position, Vec2(3.25f, 1.5f)) < .00001f &&
                  glm::distance(*lock.heel, Vec2(3.25f, 1.3f)) < .00001f &&
                  glm::distance(lock.shift, Vec2(.06f, -.04f)) < .00001f,
              "reverse platform transport restores foot locks");
        planted.carry({}, {1, 2, 3});
        check(glm::distance(*lock.tip, Vec2(4.25f, 4.6f)) < .00001f, "translate the toe anchor with the support");
        lock.tip->y = INFINITY;
        rejects([&] { planted.solve(Mat4(1), std::span(&f, 1), flat); }, "invalid toe lock");
        lock.tip.reset();
        check(glm::distance(*lock.heel, Vec2(4.25f, 4.3f)) < .00001f, "translate both plantar anchors");
        check(glm::distance(lock.position, Vec2(4.25f, 4.5f)) < .00001f, "vertical travel does not move planar locks");
        rejects([&] { planted.carry({}, {}, INFINITY); }, "invalid support turn is rejected");
    }
    auto other = f;
    other.ankle = "other";
    other.ball.x = .1f;
    std::array legs{f, other};
    pair.solve(Mat4(1), legs, flat);
    std::swap(legs[0], legs[1]);
    legs[0].ball.x += .015f;
    legs[1].ball.x -= .015f;
    band = {};
    band.maxShift = .01f;
    pair.solve(Mat4(1), legs, flat, band);
    check(pair.locks.size() == 2 && pair.locks[0].ankle == "other" && pair.locks[0].shift.x == -.01f &&
              pair.locks[1].shift.x == .01f,
          "match reordered foot locks by ankle and clamp reach");
    solve(f, flat);
    fit.locks[0].position.x += .02f;
    f.ball.x += .02f;
    solve(f, flat);
    check(fit.constraints.empty(), "carrying the previous anchor follows a moving surface");
    f.ball.x += 2;
    solve(f, flat);
    check(fit.constraints.empty() && fit.locks[0].position.x == f.ball.x, "a teleport discards stale horizontal reach");
    solve(f, above);
    check(fit.locks.empty(), "a support outside the search range cannot retain a lock");
    band.lockSpeed = 0;
    fit.solve(Mat4(1), std::span(&f, 1), flat, band);
    check(fit.locks.empty(), "zero lock speed disables tracking");
    f.plant = 1.01f;
    check(rejected([&] { solve(f, flat); }), "reject invalid plant influence");
    f = boot;
    fit.locks = {{"ankle", {INFINITY, 0}}};
    check(rejected([&] { solve(f, flat); }), "reject non-finite anchor coordinates");
    fit.locks = {{"ankle", {}, {}, Vec2(INFINITY, 0)}};
    check(rejected([&] { solve(f, flat); }), "reject non-finite heel coordinates");
    fit.locks = {{"ankle"}, {"ankle"}};
    check(rejected([&] { solve(f, flat); }), "reject duplicate lock identities");
    fit = {};
    f = boot;
    f.align = 1;
    int rays = 0;
    const auto slope = [&](Vec2 p) -> std::optional<float> {
        ++rays;
        return .2f * p.y;
    };
    solve(f, slope);
    const auto alignedRays = rays;
    check(fit.constraints.size() == 2 && fit.constraints[0].type == "aim" && fit.constraints[1].type == "reach",
          "incline rotates the foot before positioning the ankle");
    const auto normal = glm::normalize(Vec3{0, 1, -.2f});
    check(near(fit.constraints[0].target - f.joint, normal), "ankle follows the measured ground normal");
    rays = 0;
    solve(boot, slope);
    check(rays == alignedRays, "alignment reuses the existing sole probes");
    f.align = .5f;
    solve(f, slope);
    check(near(fit.constraints[0].target - f.joint, glm::normalize(normal + Vec3{0, 1, 0})),
          "blend tilt in angle space");
    f.upInAnkle = {};
    check(rejected([&] { solve(f, slope); }), "reject missing world up for a custom ankle pose");
    f = boot;
    f.clearance = -1;
    check(rejected([&] { solve(f, flat); }), "reject a negative swing gap");
    f.clearance = INFINITY;
    check(rejected([&] { solve(f, flat); }), "reject an infinite swing gap");
    f = boot;
    f.align = 1;
    std::array<FootPose3D, 9> crowd;
    for (size_t i = 0; i < crowd.size(); ++i) {
        crowd[i] = f;
        crowd[i].ankle = "foot" + std::to_string(i);
    }
    check(rejected([&] { fit.solve(Mat4(1), crowd, slope); }), "report too many simultaneous slope controls");

    // A turn bends the path of the ball, even when the ankle has no
    // forward displacement in the source. Reconstruct the world point
    // from the actual two controls, not from the uncorrected toe.
    FootingTuning3D turn;
    turn.arc = FootArc3D{2};
    auto curve = [&](float k) {
        fit = {};
        turn.arc->curvature = k;
        fit.solve(Mat4(1), std::span(&boot, 1), flat, turn);
        check(fit.constraints.size() == 2 && fit.constraints[0].type == "rotate" &&
                  fit.constraints[1].type == "reach", "steer a planted shoe with one ankle solve");
        const auto angle = glm::radians(fit.constraints[0].target.y);
        const auto actual = fit.constraints[1].target + Vec3(std::sin(angle) * boot.ball.z, -.08f,
                                                             std::cos(angle) * boot.ball.z);
        const auto theta = k * boot.ball.z;
        check(near(actual, {(1 - std::cos(theta)) / k, 0, std::sin(theta) / k}),
              "ball rolls along a signed circular path");
        check(std::abs(angle - theta) < .00001f, "forefoot turns along the tangent");
    };
    curve(2);
    curve(-2);
    // A high heel is behind its contact. Placing the ball right on
    // the inner track would force the ankle across it a few frames
    // later. Reconstruct the entire swept circle from the first solve.
    for (float side : {-1.f, 1.f}) {
        auto shoe = boot;
        shoe.hip.x = .09f * side;
        shoe.knee.x = .065f * side;
        shoe.joint.x = shoe.ball.x = shoe.heel.x = shoe.tip.x = .04f * side;
        shoe.plant = 1;
        FootingTuning3D steering;
        steering.arc = FootArc3D{side * 2, side * 8, 42};
        steering.minStance = .08f;
        steering.nearPlant = 1;
        fit = {};
        fit.solve(Mat4(1), std::span(&shoe, 1), flat, steering);
        const auto a = glm::radians(steering.arc->heading);
        const Vec2 centre{side * .5f * std::cos(a), -side * .5f * std::sin(a)};
        const auto p = fit.constraints.at(1).target;
        const float closest = centre.x * side - glm::length(Vec2(p.x, p.z) - centre);
        check(std::abs(closest - .04f) < .00002f, "reserve inside ankle clearance before supporting a bend");
        const auto planted = fit.locks.at(0);
        steering.arc->heading -= side * 3;
        fit.solve(Mat4(1), std::span(&shoe, 1), flat, steering);
        check(glm::distance(fit.locks.at(0).position, planted.position) < .00002f &&
                  glm::distance(fit.locks.at(0).heel.value(), planted.heel.value()) < .00002f,
              "a loaded heel and ball keep their world heading through a small steering correction");
    }
    rays = 0;
    fit = {};
    fit.solve(Mat4(1), std::span(&f, 1), slope, turn);
    check(fit.constraints.size() == 3 && fit.constraints[0].type == "rotate" &&
              fit.constraints[1].type == "aim" && fit.constraints[2].type == "reach" &&
              near(fit.constraints[1].target - f.joint, normal) && rays == alignedRays,
          "steer first, then fit the ground normal at the source ankle without extra probes");
    fit = {};
    turn.arc->curvature = 0;
    fit.solve(Mat4(1), std::span(&boot, 1), flat, turn);
    check(fit.constraints.empty(), "straight stride is an identity");
    turn.arc = FootArc3D{7, 12, 9, .025f};
    fit.solve(Mat4(1), std::span(&boot, 1), flat, turn);
    check(fit.constraints.size() == 2 && std::abs(fit.constraints[0].target.y - 9) < .0001f &&
              std::abs(glm::distance(fit.constraints[1].target, boot.joint) - .025f) < .0001f,
          "limit both reach and ankle twist in a tight bend");
    turn.airborne = true;
    fit.solve(Mat4(1), std::span(&boot, 1), flat, turn);
    check(fit.constraints.empty(), "a flight keeps the authored foot trajectory");
    turn.airborne = false;
    check(rejected([&] { fit.solve(Mat4(1), crowd, flat, turn); }), "respect the turn control budget");
    turn.arc->curvature = INFINITY;
    check(rejected([&] { fit.solve(Mat4(1), std::span(&boot, 1), flat, turn); }), "reject infinite curvature");
}
