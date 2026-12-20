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
