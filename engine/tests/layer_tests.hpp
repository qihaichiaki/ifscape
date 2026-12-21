// A deliberately out-of-order tree. The foot and scarf must keep their
// locomotion channels while the upper body aims independently.
void layerTests() {
    using namespace animation;
    Rig rig;
    ClipLibrary::Entries entries;
    rig.nodes.resize(5);
    rig.nodeNames={{"tip",0},{"spine",1},{"foot",2},{"hips",3},{"scarf",4}};
    rig.nodes[0].parent=rig.nodes[4].parent=1;
    rig.nodes[0].translation={0,0,1};
    rig.nodes[1].parent=rig.nodes[2].parent=3;
    rig.parents = {1, 3, 3, -1, 1};
    rig.nodes[1].translation={0,1,0};
    rig.skins.push_back({{0,1},{Mat4(1),Mat4(1)}});
    const auto track = [&](const char* clip, size_t i, Track::Channel channel, Vec4 a, Vec4 b) {
        auto& c = entries[clip];
        c.duration=1;
        c.tracks.push_back({channel,Track::Linear,i,{0,1},{a,b}});
    };
    const Vec4 origin(0),q(0,0,0,1),yaw(0,.70710678f,0,.70710678f);
    track("walk",3,Track::Rotation,yaw,yaw);
    track("walk",2,Track::Translation,origin,{0,0,2,0});
    track("walk",4,Track::Translation,origin,{0,0,6,0});
    track("walk",1,Track::Translation,origin,{0,4,0,0});
    track("aim",3,Track::Rotation,q,q);
    track("aim",1,Track::Rotation,q,q);
    track("aim",2,Track::Translation,origin,{0,0,12,0});
    track("aim",4,Track::Translation,origin,{0,0,18,0});
    track("aim",0,Track::Translation,{0,0,1,0},{0,0,5,0});
    track("lean",1,Track::Rotation,q,yaw);
    track("lean",1,Track::Scale,Vec4(1),Vec4(3));
    rig.library = std::make_shared<ClipLibrary>(std::move(entries));
    Mesh mesh;
    mesh.model="assets/person.glb";
    mesh.animation="walk";
    mesh.time=.5f;
    auto& layer=mesh.layers.emplace_back();
    layer.animation="aim";
    layer.root="spine";
    layer.exclude={"scarf"};
    layer.time=.25f;
    const auto at=[&](size_t i) { return Vec3(rig.evaluate(mesh).matrices.at(i)[3]); };
    const auto close=[](Vec3 a,Vec3 b){return glm::length(a-b)<.00002f;};
    check(close(at(0),{2,2,0}) && close(at(2),{1,0,0}) && close(at(4),{3,2,0}),
          "layer inherits parent rotation, preserves unkeyed translation, legs and excluded branch");
    {
        auto actor = mesh;
        auto& aim = actor.layers[0];
        aim.modelSpaceRotation = true;
        Inertia3D tick;
        tick.root = "spine";
        tick.modelSpaceRotation = true;
        tick.exclude = {"scarf"};
        advanceInertia(rig, actor, tick);
        auto other = actor;
        aim.weight = 0;
        tick.halfLife = .045f;
        advanceInertia(rig, actor, tick);
        const auto response = rig.evaluate(actor);
        const Vec3 tip(response.matrices[0][3]);
        check(tip.x > .02f && tip.x < .3f && tip.z > .94f && close(response.matrices[2][3], {1,0,0}) &&
                  close(rig.evaluate(actor, true).matrices[0][3], {1,2,0}),
              "inertia3D filters layer changes before skinning without delaying leg or translation channels");
        check(close(rig.evaluate(other).matrices[0][3], {0,2,2}) &&
                  response.palettes[0][0] == response.matrices[0] && rig.evaluate(actor).matrices == response.matrices,
              "inertia3D immutable snapshots are stable under repeated draws");
        const auto first = actor.inertia;
        tick.seconds = 0;
        advanceInertia(rig, actor, tick);
        check(actor.inertia == first, "inertia3D preserves paused history");
        tick.seconds = 1.f / 60;
        auto interrupted = actor;
        tick.weight = 0;
        advanceInertia(rig, interrupted, tick);
        tick.weight = 1;
        advanceInertia(rig, interrupted, tick);
        check(close(rig.evaluate(interrupted).matrices[0][3], {1,2,0}),
              "re-entering inertia3D after a held unfiltered input does not kick the joint");
        tick.exclude = {"foot"};
        rejects([&] { advanceInertia(rig, actor, tick); }, "inertia3D rejects exclusions outside root");
        tick.exclude.clear();
        for (int step = 0; step < 40; ++step)
            advanceInertia(rig, actor, tick);
        check(close(rig.evaluate(actor).matrices[0][3], {1,2,0}), "inertia3D tracks a held goal without feedback");
        aim.weight = 1;
        tick.reset = true;
        advanceInertia(rig, actor, tick);
        check(close(rig.evaluate(actor).matrices[0][3], {0,2,2}), "inertia3D reset takes the authored pose");
    }
    rig.ambiguous[1] = {2};
    rejects([&] { rig.evaluate(mesh); }, "a duplicate layer root needs an explicit node index");
    layer.root = "#1";
    layer.exclude = {"#4"};
    check(close(at(0), {2, 2, 0}) && close(at(4), {3, 2, 0}), "indexed root and excluded child");
    layer.exclude = {"#5"};
    rejects([&] { rig.evaluate(mesh); }, "mask index outside the default scene");
    rig.ambiguous.clear();
    layer.root = "spine";
    layer.exclude = {"scarf"};
    layer.modelSpaceRotation=true;
    check(close(at(0),{0,2,2}) && close(at(2),{1,0,0}) && close(at(4),{0,2,3}),
          "mask root compensates animated parent without moving foot");
    check(close(Vec3(rig.evaluate(mesh).palettes[0][0][3]),at(0)),"skin palette uses final layered pose");
    layer.weight=.5f;
    const float a=1.5f*std::sqrt(.5f);
    check(close(at(0),{a,2,a}),"weighted model-space aim interpolates around spine");
    layer.weight=1;
    layer.modelSpaceRotation=false;
    layer.additive=true;
    layer.reference="aim";
    layer.referenceTime=.125f;
    check(close(at(0),{1.5f,2,0}),"translation delta from named reference");
    layer.referenceTime=.25f;
    check(close(at(0),{1,2,0}),"additive layer at its reference is neutral");
    layer.referenceTime=0;
    layer.reference.clear();
    layer.animation="lean";
    layer.time=1.f;
    layer.loop=false;
    check(close(at(0),{0,2,-3}),"additive local scale and rotation");
    layer.modelSpaceRotation=true;
    rejects([&]{rig.evaluate(mesh);},"incompatible layer modes");
    layer.modelSpaceRotation=false;
    layer.root="missing";
    layer.weight=0;
    rejects([&]{rig.evaluate(mesh);},"invalid node in muted layer");
    layer.root="spine";
    layer.exclude={"foot"};
    rejects([&]{rig.evaluate(mesh);},"excluded node outside mask");
    layer.exclude.clear();
    layer.speed=-.5f;
    mesh.advance(.5f);
    check(layer.time==.75f,"muted layers advance independently of primary blend");
    mesh.play("walk",true);
    check(mesh.layers.size()==1 && mesh.layers.front().time==.75f,"primary play keeps overlays");
    mesh.layers.clear();
    mesh.animation.clear();
    mesh.layers.push_back({"aim","spine"});
    mesh.layers[0].time=.75f;
    mesh.layers.push_back(mesh.layers[0]);
    mesh.layers[1].time=.25f;
    mesh.layers[1].weight=.5f;
    check(close(at(0),{0,1,3}),"order of two layers over bind pose");
    World world;
    const auto input=Json::parse(R"({"name":"layers","entities":[{"id":"crew","mesh":{"model":"assets/crew.glb",
        "layers":[{"animation":"aim","root":"spine","exclude":["scarf"],"modelSpaceRotation":true},
                  {"animation":"lean","weight":0.3,"additive":true,"reference":"lean","referenceTime":0.1}]}}]})");
    world=World::fromJson(input);
    check(world.get("crew").mesh->layers==World::fromJson(world.toJson()).get("crew").mesh->layers,
          "scene layer roundtrip");
    auto bad=input;
    bad["entities"][0]["mesh"]["layers"][0]["weight"]=-1;
    rejects([&]{World::fromJson(bad);},"reject invalid scene layer weight");
    bad=input;
    bad["entities"][0]["mesh"]["layers"][0]["weigth"]=1;
    rejects([&]{World::fromJson(bad);},"reject misspelled layer property");
}
