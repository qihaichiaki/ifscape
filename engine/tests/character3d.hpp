// Included in the core test namespace.
void character3DTests() {
    struct Course {
        World world;
        Physics physics;
        Collision3D scene{physics};
        Character3D actor;
        CharacterTuning3D tuning;
        Entity& box(const char* name,Vec3 center,Vec3 size) {
            auto& object=world.create(name);
            object.position=center;
            object.body3d.emplace().size=size;
            return object;
        }
        void ground() { box("floor",{0,-.5f,0},{100,1,100}); }
        void step(Controls3D input={}) {
            physics.sync(world);
            actor.step(scene,input,tuning);
        }
        void walk(int frames,float speed=1) { while (frames-->0) step({{speed,0}}); }
    };
    {
        Course c; c.ground();
        auto& a=c.actor;
        c.step();
        check(a.grounded() && a.landed && a.floorId=="floor" && !a.stuck,"spawn above support");
        const auto rest=a.feet;
        for (int i=0;i<120;++i) c.step();
        check(glm::length(a.feet-rest)<.00001f && !a.landed,"flat contact is quiet");
        for (int i=0;i<10;++i) c.step({{1,1}});
        check(std::abs(glm::length(a.velocity)-6)<.001f,"diagonal move normalization");
        for (int i=0;i<12;++i) c.step();
        check(a.velocity==Vec3(0),"ground braking");
        c.tuning.slope=90;
        rejects([&]{c.step();},"invalid slope");
        c.tuning={}; c.tuning.stepHeight=-1;
        rejects([&]{c.step();},"invalid step");
    }
    for (bool flat : {false,true}) for (float input:{1.f,.1f}) for (float height:{.25f,.32f,.33f}) {
        Course c; c.ground();
        c.tuning.flatBase = flat;
        c.box("step",{2,height*.5f,0},{2,height,4});
        c.walk(input==1?20:165,input);
        const auto& a=c.actor;
        if (height<=c.tuning.stepHeight)
            check(a.floorId=="step" && a.feet.x>1.4f && std::abs(a.feet.y-height)<.004f,
                  "slow and fast steps up to the allowed height");
        else check(a.floorId=="floor" && a.wallId=="step" && a.feet.x<.68f,"step exceeds limit");
    }
    {
        Course c; c.ground();
        c.box("step",{2,.14f,0},{2,.28f,4});
        c.box("roof",{2,2.45f,0},{3,1,4});
        c.walk(45);
        check(c.actor.floorId=="floor" && c.actor.feet.x<.7f && !c.actor.stuck,"stair requires head clearance");
    }
    for (bool flat : {false,true}) for (float degrees:{30.f,48.f,49.f}) {
        Course c; c.ground();
        c.tuning.flatBase = flat;
        c.box("ramp",{3,-.5f,0},{10,.8f,10}).rotation.z=degrees;
        c.walk(60);
        const auto& a=c.actor;
        if (degrees<=c.tuning.slope) {
            check(a.floorId=="ramp" && a.feet.y>1 && std::abs(a.floorNormal.y-std::cos(glm::radians(degrees)))<.0001f,
                  "ascend rotated support");
            for (int i=0;i<44;++i) {
                c.walk(1,-1);
                check(a.grounded() && !a.stuck,"follow the downslope without bouncing");
            }
        } else check(a.floorId=="floor" && a.wallId=="ramp" && a.feet.x<3,"slope limit");
    }
    {
        Course c; c.ground();
        auto& a=c.actor;
        c.box("wall",{2,2,0},{.1f,4,20});
        for (int i=0;i<48;++i) c.step({{1,-1}});
        check(a.wallId=="wall" && a.feet.z<-2 && a.feet.x<1.61f && a.wallNormal.x<-.99f,"wall slide");
        c.box("front",{0,2,-4},{8,4,.1f});
        for (int i=0;i<30;++i) c.step({{1,-1}});
        check(!a.stuck && a.feet.x<1.61f && a.feet.z>-3.61f && a.velocity==Vec3(0),"inside corner");
    }
    {
        Course c; c.ground();
        c.box("trigger",{2,1,0},{.01f,2,2}).body3d->sensor=true;
        c.box("wall",{4,1,0},{.01f,2,2});
        c.box("past",{6,1,0},{.01f,2,2}).body3d->sensor=true;
        c.tuning.speed=600; c.tuning.accel=50000;
        c.walk(1);
        check(c.actor.feet.x>3.6f && c.actor.feet.x<3.65f &&
              c.actor.sensors==std::vector<std::string>{"trigger"},"swept pickups only on the accepted path");
        c.actor.feet={1.99f,0,0}; c.actor.velocity={}; c.step();
        check(c.actor.sensors==std::vector<std::string>{"trigger"},"stationary sensor overlap");
        c.tuning.mask=2;
        c.step();
        check(!c.actor.grounded() && c.actor.sensors.empty(),"controller mask");
    }
    for (float speed : {1.35f,3.65f,6.45f}) {
        Course c;
        c.box("pier",{-2,-.5f,0},{4,1,4});
        c.box("deck",{2,-1.32f,0},{2,1,4});
        c.tuning.speed=speed;
        c.tuning.flatBase=true;
        c.tuning.snap=.27f;
        c.tuning.radius=.31f;
        auto& a=c.actor;
        a.feet={-.95f,0,0};
        c.step();
        int edges=0;
        for (int i=0; i<80 && a.grounded(); ++i) {
            c.walk(1);
            check(std::abs(a.feet.y-c.tuning.skin)<.0001f && a.floorNormal.y>.9999f,
                  "a rounded collider must not roll the feet down a level lip");
            if (a.grounded() && a.feet.x>.09f) ++edges;
        }
        check(edges>0 && !a.grounded() && !a.stuck && a.grace>0 && std::abs(a.velocity.x-speed)<.001f,
              "walk off a pier once, without braking or losing jump grace");
        c.step({{1,0},true});
        check(a.jumped && a.velocity.y>0,"jump from the end of the flat support");
    }
    auto apex=[](int release) {
        Course c; c.ground(); c.step();
        float peak=0;
        int jumps=0,landings=0;
        for (int i=0;i<60;++i) {
            c.step({{},i==0,i<release});
            peak=std::max(peak,c.actor.feet.y);
            jumps+=c.actor.jumped; landings+=c.actor.landed;
        }
        check(jumps==1 && landings==1 && c.actor.grounded(),"one takeoff, one landing");
        return peak;
    };
    const float high=apex(60),shortHop=apex(1);
    check(high>1.2f && shortHop>.2f && shortHop<.4f,"jump height responds to release");
    {
        Course c; c.ground();
        c.box("ceiling",{0,2.8f,0},{5,1,5});
        c.step({{},true});
        for (int i=0;i<12 && c.actor.ceilingId.empty();++i) c.step();
        check(c.actor.ceilingId=="ceiling" && c.actor.feet.y<.501f && c.actor.velocity.y==0,"ceiling clips jump");
    }
    for (int delay:{3,9}) {
        Course c; c.ground(); c.step();
        c.world.destroy("floor");
        for (int i=0;i<delay;++i) c.step();
        c.step({{},true});
        check(c.actor.jumped==(delay==3),"jump grace after edge");
    }
    for (bool cancelled:{false,true}) {
        Course c; c.ground();
        c.actor.feet.y=.06f; c.actor.velocity.y=-1;
        c.step({{},true});
        check(!c.actor.jumped && c.actor.queued>0,"buffer a jump during descent");
        c.step({{},false,true,cancelled});
        for (int i=0;i<6 && !c.actor.jumped;++i) c.step();
        check(c.actor.jumped!=cancelled,"cancel pending jump on focus loss");
    }
    {
        Course c;
        auto& hand=c.box("hand",{1,0,-2},{3.66f,.54f,10.267f});
        hand.body3d->type="kinematic";
        hand.body3d->localOffset={0,-.27f,2.9235f};
        hand.body3d->offset={.42f,0,0};
        hand.scale={.44f,2,1};
        auto& a=c.actor;
        a.feet={1.42f,0,-1.5f};
        c.step();
        for (int i=1;i<=72;++i) {
            const auto last=a.feet;
            hand.rotation.y=5.f*i;
            hand.position.y+=.025f;
            c.step();
            const auto phi=glm::radians(hand.rotation.y);
            const Vec3 target=hand.position+Vec3(.42f+.5f*std::sin(phi),.002f,.5f*std::cos(phi));
            check(a.floorId=="hand" && glm::length(a.feet-target)<.0004f,
                  "offset lift pivots with its authored axle through a full revolution");
            check(glm::length(a.feet-last-a.carried)<.00005f,"platform movement distinct from stride");
            check(std::abs(a.carriedYaw - 5.f) < .0001f, "yaw follows the same anchor across a full turn");
        }
        c.step();
        check(glm::length(a.carried) < .00001f && a.carriedYaw == 0,
              "stopped platform resets carried displacement and turn");
        hand.body3d->localOffset={0,-.27f,9};
        c.step();
        check(a.grounded() && std::abs(a.carried.z-6.0765f)<.00002f,"runtime pivot edit updates contacts");
    }
    {
        Course c;
        auto& base=c.box("platform",{0,-.5f,0},{6,1,6});
        auto& a=c.actor;
        a.feet.x=1; c.step();
        base.position+=Vec3(.2f,.1f,0); base.rotation.y=90;
        c.step();
        check(a.grounded() && glm::length(a.feet-Vec3(.2f,.102f,-1))<.002f,"inherit translation and rotation");
        base.position.x+=.04f;
        c.step({{},true});
        check(a.jumped && std::abs(a.velocity.x-2.4f)<.001f,"takeoff carries platform momentum");
        a={}; c.step(); c.world.destroy("platform");
        c.box("platform",{20,-.5f,0},{6,1,6});
        c.step();
        check(!a.grounded() && a.feet.x == 0 && a.carriedYaw == 0, "replacement body cannot transport the passenger");
    }
    {
        Course c;
        auto& base = c.box("turntable", {0, -.5f, 0}, {8, 1, 8});
        base.body3d->type = "kinematic";
        base.rotation.y = 175;
        c.tuning.turnWithSupport = true;
        auto& a = c.actor;
        c.step();
        check(a.grounded() && a.carriedYaw == 0, "support landing never changes the chosen heading");
        base.rotation.y = -175;
        c.step();
        check(a.carried == Vec3(0) && std::abs(a.carriedYaw - 10) < .0001f,
              "stationary pivot follows the short turn across 180");
        base.rotation.y = 175;
        c.step({{1, 0}});
        check(std::abs(a.carriedYaw + 10) < .0001f && a.velocity.x > 0 && a.velocity.z == 0,
              "turntable delta leaves player controls in world axes");
        a.feet.z = 1;
        base.rotation.y = -140;
        c.step();
        check(a.carried == Vec3(0) && a.carriedYaw == 0, "teleports detach previous heading");
        base.rotation.y = -138;
        c.step({{}, true});
        check(a.jumped && std::abs(a.carriedYaw - 2) < .0001f && !a.supportRotation,
              "takeoff reports the final support turn");
        base.rotation.y = -124;
        c.step();
        check(!a.grounded() && a.carriedYaw == 0, "no platform turn in flight");
        a.supportRotation = glm::quat(0, 0, 0, 0);
        rejects([&] { c.step(); }, "invalid saved platform rotation");
    }
    {
        Course c;
        auto& bridge = c.box("bridge", {0, -.5f, 0}, {6, 1, 6});
        bridge.rotation.y = 43;
        c.step();
        bridge.rotation.x = 7;
        c.step();
        check(c.actor.grounded() && std::abs(c.actor.carriedYaw) < .0001f,
              "raising a tilted bridge does not turn a rider");
    }
    for (float degrees : {-3.f, 3.f}) {
        Course still, turn;
        still.ground();
        auto& deck = turn.box("deck", {0, -.5f, 0}, {38, 1, 38});
        deck.body3d->type = "kinematic";
        for (auto* c : {&still, &turn}) {
            c->actor.feet.x = 1.8f;
            c->tuning.turnWithSupport = true;
            c->tuning.speed = 8.830779f;
            c->tuning.accel = 32;
            c->tuning.brake = 44;
        }
        for (int tick = 0; tick <= 120; ++tick) {
            deck.rotation.y = degrees * tick;
            const auto angle = glm::radians(deck.rotation.y);
            const float speed = tick >= 15 && tick < 84 ? 1.f : 0.f;
            still.step({{0, -speed}});
            turn.step({{-speed * std::sin(angle), -speed * std::cos(angle)}});
            const auto local = turn.world.localPoint("deck", turn.actor.feet) + deck.position;
            check(turn.actor.grounded() && glm::distance(local, still.actor.feet) < .00005f,
                  "equal deck-local sprint and release follow the stationary course while the support turns");
        }
    }
    for (bool local : {false, true})
        for (float inherit : {0.f, .5f, 1.f}) {
            Course c;
            auto& base = c.box("platform", {0, -.5f, 0}, {8, 1, 8});
            base.body3d->type = "kinematic";
            auto& a = c.actor;
            auto& t = c.tuning;
            t.inherit = inherit;
            t.turnWithSupport = local;
            t.brake = t.airBrake = 0;
            a.feet.x = 1.8f;
            c.step();
            const auto before = a.feet;
            a.velocity = {2, 0, 1};
            base.rotation.y = 3;
            base.position += Vec3(.04f, .02f, 0);
            c.step({{}, true});
            const auto angle = glm::radians(local ? 3.f : 0.f);
            const auto co = std::cos(angle), sn = std::sin(angle);
            const Vec3 relative(2 * co + sn, t.jump - t.gravity * dt, co - 2 * sn);
            const Vec3 world = relative + a.carried * (inherit / dt);
            check(a.jumped && glm::distance(a.feet, before + a.carried + relative * dt) < .00001f &&
                      glm::distance(a.velocity, world) < .00001f,
                  "jump on a rotating lift combines the chosen ground heading and support momentum exactly once");
            const auto released = a.feet;
            base.rotation.y = -47;
            base.position.x += 1;
            c.step();
            check(a.carriedYaw == 0 && a.carried == Vec3(0) &&
                      glm::distance(a.feet, released + (world - Vec3(0, t.gravity * dt, 0)) * dt) < .00001f,
                  "changing the platform trajectory after takeoff cannot turn airborne momentum");
        }
    {
        Course c;
        auto& base = c.box("platform", {-1.5f, -.5f, 0}, {3, 1, 6});
        base.body3d->type = "kinematic";
        c.box("still", {2.5f, -.5f, 0}, {5, 1, 6});
        c.tuning.turnWithSupport = true;
        c.tuning.brake = 0;
        auto& a = c.actor;
        a.feet.x = -.055f;
        c.step();
        check(a.floorId == "platform", "approach flush landing on rotating support");
        a.velocity.x = 6;
        base.rotation.y = 3;
        c.step();
        check(a.floorId == "still" && std::abs(a.carriedYaw - 3) < .0001f && a.velocity.z < -.31f,
              "stepping onto static ground applies the previous support turn once");
        const auto last = a.feet, velocity = a.velocity;
        base.rotation.y = 12;
        c.step();
        check(a.floorId == "still" && a.carriedYaw == 0 && a.velocity == velocity &&
                  glm::distance(a.feet, last + velocity * dt) < .00001f,
              "a new floor never reuses the previous support's frame");
    }
    for (float inherit : {0.f, .5f, 1.f})
        for (float lift : {-.05f, .05f})
            for (bool held : {false, true}) {
                Course c;
                auto& base = c.box("platform", {0, -.5f, 0}, {8, 1, 8});
                base.body3d->type = "kinematic";
                auto& a = c.actor;
                a.feet.x = 1.8f;
                auto& t = c.tuning;
                t.inherit = inherit;
                t.airBrake = 0;
                c.step();
                const auto start = a.feet;
                base.position += Vec3(.08f, lift, 0);
                base.rotation.y = 3;
                c.step({{1, 0}, true, held});
                const float cut = held ? 1 : t.cut;
                const Vec3 relative(t.accel * dt, t.jump * cut - t.gravity * dt, 0);
                const auto phi = glm::radians(base.rotation.y);
                const Vec3 carried(.08f + 1.8f * (std::cos(phi) - 1), lift, -1.8f * std::sin(phi));
                const auto transfer = Vec3(carried.x, std::max(0.f, lift) * cut, carried.z) * (inherit / dt);
                check(a.jumped && glm::distance(a.carried, carried) < .00001f &&
                          glm::distance(a.feet, start + carried + relative * dt) < .00001f,
                      "jump advances relative to a translating, rotating lift exactly once");
                check(glm::distance(a.velocity, relative + transfer) < .00002f,
                      "takeoff keeps scaled horizontal and upward momentum");
                const auto takeoff = a.feet;
                c.step();
                check(a.carried == Vec3(0) &&
                          glm::distance(a.feet, takeoff + (relative + transfer - Vec3(0, t.gravity * dt, 0)) * dt) <
                              .00001f,
                      "first airborne step integrates inherited velocity without reusing the support");
            }
    for (bool lift : {false, true}) {
        Course c;
        auto& base = c.box("platform", {0, -.5f, 0}, {8, 1, 8});
        if (lift)
            c.box("roof", {0, 2.25f, 0}, {8, .5f, 8});
        else
            c.box("wall", {.615f, 1, 0}, {.3f, 4, 4});
        c.step();
        base.position += lift ? Vec3(0, .05f, 0) : Vec3(.08f, 0, 0);
        c.step({{}, true});
        const auto& a = c.actor;
        check(a.jumped && a.wallId.empty() && a.ceilingId.empty(), "no early collision from duplicate platform travel");
        c.step();
        check(lift ? (a.ceilingId == "roof" && a.velocity.y == 0) : (a.wallId == "wall" && a.velocity.x == 0),
              "first airborne sweep clips outgoing velocity against real obstacles");
    }
    {
        Course c;
        auto& base = c.box("platform", {0, -.5f, 0}, {8, 1, 8});
        c.box("wall", {.59f, 1, 0}, {.3f, 4, 4});
        c.box("roof", {0, 2.2f, 0}, {8, .5f, 8});
        c.step();
        base.position += Vec3(.08f, .05f, 0);
        c.step({{1, 0}, true});
        const auto& a = c.actor;
        check(a.jumped && a.wallId == "wall" && a.ceilingId == "roof" && a.velocity == Vec3(0),
              "contacts during launch clip the inherited velocity as well as the input");
    }
    {
        Course c; c.ground();
        c.actor.feet.y=-.18f; c.step();
        check(c.actor.grounded() && c.actor.feet.y>0,"spawn penetration recovery");
        c.box("roof",{0,2.1f,0},{3,1,3}); c.step();
        check(c.actor.stuck && !c.actor.grounded() && c.actor.velocity==Vec3(0),"report impossible clearance");
    }
}
