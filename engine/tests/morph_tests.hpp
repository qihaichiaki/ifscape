// Exercise the same GLB channel and pose code used by rendering without a GL context.
void morphTests() {
    const auto root=pathFromUtf8(TEST_OUTPUT)/"morph";
    writeJsonFile(root/"game.json",Json::parse(R"({"id":"shape","width":320,"height":180,"scene":"scenes/main.json"})"));
    writeJsonFile(root/"scenes/main.json",Json::parse(R"({"name":"shapes","entities":[
      {"id":"a","mesh":{"model":"assets/face.gltf","morphs":[{"node":"Eye","target":"Smile","weight":0.7}]}},
      {"id":"b","mesh":{"model":"assets/face.gltf"}}]})"));
    auto data=Json::parse(R"({
      "asset":{"version":"2.0"},"scene":0,"scenes":[{"nodes":[0]}],
      "nodes":[{"name":"root","children":[1,2]},{"name":"Eye","mesh":0,"weights":[0.25,-0.5]},
               {"name":"Mouth","mesh":0,"translation":[2,0,1]}],
      "meshes":[{"weights":[0.1,0.2],"extras":{"targetNames":["Smile","\u770b"]},
                 "primitives":[{"attributes":{"POSITION":0},"targets":[{"POSITION":0},{"POSITION":0}]}]}],
      "buffers":[{"uri":"take.bin","byteLength":124}],
      "bufferViews":[{"buffer":0,"byteLength":36},{"buffer":0,"byteOffset":36,"byteLength":8},
        {"buffer":0,"byteOffset":44,"byteLength":16},{"buffer":0,"byteOffset":60,"byteLength":48},
        {"buffer":0,"byteOffset":108,"byteLength":4},{"buffer":0,"byteOffset":112,"byteLength":2},
        {"buffer":0,"byteOffset":116,"byteLength":8}],
      "accessors":[{"bufferView":0,"componentType":5126,"count":3,"type":"VEC3"},
        {"bufferView":1,"componentType":5126,"count":2,"type":"SCALAR"},
        {"bufferView":2,"componentType":5126,"count":4,"type":"SCALAR"},
        {"bufferView":3,"componentType":5126,"count":12,"type":"SCALAR"},
        {"bufferView":4,"componentType":5120,"normalized":true,"count":4,"type":"SCALAR"},
        {"componentType":5126,"count":4,"type":"SCALAR","sparse":{"count":2,
          "indices":{"bufferView":5,"componentType":5121},"values":{"bufferView":6}}}],
      "animations":[
        {"name":"flare","samplers":[{"input":1,"output":2}],
         "channels":[{"sampler":0,"target":{"node":1,"path":"weights"}}]},
        {"name":"spark","samplers":[{"input":1,"output":3,"interpolation":"CUBICSPLINE"}],
         "channels":[{"sampler":0,"target":{"node":1,"path":"weights"}}]},
        {"name":"hold","samplers":[{"input":1,"output":4,"interpolation":"STEP"}],
         "channels":[{"sampler":0,"target":{"node":2,"path":"weights"}}]},
        {"name":"sparse","samplers":[{"input":1,"output":5}],
         "channels":[{"sampler":0,"target":{"node":2,"path":"weights"}}]}
      ]})");
    writeJsonFile(root/"assets/face.gltf",data);
    float raw[]={0,0,0, 1,0,0, 0,1,0, 0,2, 0,.2f,1,-.4f,
        0,0,.1f,-.3f,.7f,-.5f,-.5f,.3f,.9f,.3f,0,0, 0,0,.8f,.1f};
    static_assert(sizeof raw==124);
    auto* bytes=reinterpret_cast<uint8_t*>(raw);
    bytes[108]=128; bytes[110]=127; bytes[111]=64;
    bytes[113]=2;
    writeBytes(root/"assets/take.bin",{bytes,sizeof raw});
    Runtime app({root},{},true);
    app.start();
    auto& c=app.context();
    auto& m=*c.world.get("a").mesh;
    const auto close=[](float a,float b){return std::abs(a-b)<.00001f;};
    const auto at=[&](std::string_view n="Eye",std::string_view t="Smile"){return c.morph3D("a",n,t);};
    check(close(at(),.7f) && close(at("Mouth"),.1f) && close(c.morph3D("b","Eye","Smile"),.25f),
          "node override, default and instance independence");
    m.morph3D("Eye","Smile",std::nullopt);
    check(close(at(),.25f) && close(at("#1","#1"),-.5f),"clear override and explicit morph indices");
    m.play("flare");
    m.time=1;
    check(close(at(),.5f) && close(at("Eye","看"),-.1f),"multicomponent weight interpolation");
    m.crossFade("spark",1);
    m.blendTime=1;
    m.blendWeight=.5f;
    check(close(at(),.65f) && close(at("Eye","看"),-.15f),"cubic tangent units and shape crossfade");
    m.play("flare");
    m.time=1;
    auto& layer=m.layers.emplace_back();
    layer.animation="spark"; layer.time=1; layer.weight=.5f;
    layer.root="root"; layer.exclude={"Eye"};
    check(close(at(),.5f),"morph exclusion");
    layer.exclude.clear();
    layer.additive=true; layer.reference="flare"; layer.referenceTime=.5f;
    check(close(at(),.775f) && close(at("Mouth"),.1f),"additive morph from named reference");
    m.morph3D("Eye","Smile",-1.5f);
    check(close(at(),-1.5f),"negative runtime morph has final say");
    m.morph3D("Eye","Smile",0.f);
    check(close(at(),0.f),"explicit zero over animation");
    m.morph3D("Eye","Smile",std::nullopt);
    m.layers.clear();
    m.play("hold",false);
    m.time=1.999f;
    check(at("Mouth")==-1.f && close(at(),.25f),"signed normalized held morph");
    m.time=2;
    check(at("Mouth")==1.f && close(at("Mouth","#1"),64.f/127.f),"step endpoint");
    m.play("sparse");
    m.time=1;
    check(close(at("Mouth"),.45f) && close(at("Mouth","#1"),0.f),"sparse weight values with zero base");
    check(Vec3(c.socket("a","Mouth")[3])==Vec3(2,0,1),"surface shape leaves skeletal attachments unchanged");
    rejects([&]{ at("root"); },"node has no targets");
    rejects([&]{ at("Mouth","#2"); },"missing morph index");
    rejects([&]{ m.morph3D("Eye","Smile",std::numeric_limits<float>::infinity()); },"nonfinite morph");
    m.morph3D("Eye","Smile",.4f);
    m.morph3D("#1","#0",.2f);
    rejects([&]{ at(); },"two aliases cannot override one target");

    m.morphs.clear();
    graphMorphTests(c, m);
    auto ambiguous=data;
    ambiguous["nodes"][2]["name"]="Eye";
    ambiguous["meshes"][0]["extras"]["targetNames"][1]="Smile";
    writeJsonFile(root/"assets/ambiguous.gltf",ambiguous);
    m.model="assets/ambiguous.gltf";
    rejects([&]{ at(); },"ambiguous morph node");
    rejects([&]{ at("#1","Smile"); },"ambiguous morph target");
    check(close(at("#1","#0"),.25f),"indices disambiguate both names");
    auto badView=data;
    badView["bufferViews"][5]["target"]=34962;
    writeJsonFile(root/"assets/invalid-view.gltf",badView);
    m.model="assets/invalid-view.gltf";
    rejects([&]{ at(); },"sparse indices cannot target a vertex buffer");

    data["animations"][0]["samplers"][0]["output"]=1;
    writeJsonFile(root/"assets/invalid.gltf",data);
    m.model="assets/invalid.gltf";
    rejects([&]{ at(); },"wrong morph channel width");
}
