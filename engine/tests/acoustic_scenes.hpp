#pragma once

void acousticSceneTests(Assets& assets,const fs::path& folder) {
    const auto root=folder/"acoustic-scenes";
    const std::string clip="assets/bell.wav";
    auto description=Json::parse(R"({
        "name":"arcade", "camera3d":{"eye":[0,0,0],"target":[0,0,-1]},
        "prefabs":{"bell":{"emitter3d":{"file":"assets/bell.wav","range":20,"mask":1}}},
        "entities":[
            {"id":"carrier","position":[0,0,-4]},
            {"id":"chime","parent":"carrier","prefab":"bell"},
            {"id":"wall","position":[0,0,-2],"body3d":{"size":[1,2,0.5]}},
            {"id":"outside","acousticZone":{"size":[40,20,20],"dry":1,"reverb":{"gain":0.25}}},
            {"id":"hall","acousticZone":{"size":[8,8,8],"fade":2,"priority":3,"dry":0.5,
               "reverb":{"gain":0.75,"decay":4.5}}}
        ]
    })");
    auto world=World::fromJson(description);
    check(World::fromJson(world.toJson()).toJson()==world.toJson(),"acoustic sparse components round trip");
    world.destroy("carrier");
    check(world.emitters3D().empty(),"destroying parent releases child emitter");
    world.create("copy","bell");
    check(world.emitters3D().at("copy").file==clip,"emitter on a dynamically spawned prefab");
    world.setEmitter3D("copy",std::nullopt);
    check(world.emitters3D().empty(),"remove a single component");
    for (const auto* bad:{"assets/../data.wav","assets/skip.mp3","assets/x?.wav","assets/.private/z.wav"})
        rejects([&]{world.setEmitter3D("copy",Emitter3D{bad});},"reject non-canonical emitter path");
    for (const Json& value:{Json(-1),Json(65536),Json(.2),Json(true),Json(uint64_t(-1))}) {
        auto bad=description;
        bad["prefabs"]["bell"]["emitter3d"]["mask"]=value;
        rejects([&]{World::fromJson(bad);},"reject invalid emitter mask");
    }
    for (const auto* bad:{R"({"size":[2,0,2]})",R"({"reverb":{"decay":-1}})",
                          R"({"priority":4294967296})",R"({"dry":1.2})",R"({"reverb":{"wrong":0}})"}) {
        auto invalid=description;
        invalid["entities"][4]["acousticZone"]=Json::parse(bad);
        rejects([&]{World::fromJson(invalid);},"reject invalid acoustic zone");
    }

    writeJsonFile(root/"game.json",{{"id","acoustic_test"},{"width",320},{"height",180},{"scene","scenes/hall.json"}});
    writeJsonFile(root/"scenes/hall.json",description);
    writeBytes(root/clip,sound);
    Runtime player({root},{},true);
    player.start();
    auto& c=player.context();
    auto advance=[&](int n=3){while (n--) player.tick();};
    const auto first=c.acousticInfo();
    check(first["dominant"]=="hall" && first["dry"]==.5 && first["wet"]==.75 &&
          first["voices"][0]["occlusion"]==1 && first["rays"]==3,"listener starts behind a solid wall");
    c.world.camera3d.eye.x=3;
    c.world.camera3d.target.x=3;
    advance(6);
    auto info=c.acousticInfo();
    check(info["wet"]==.5 && info["dry"]==.75 && info["weights"].size()==2 &&
          info["voices"][0]["occlusion"]==0,"soft edge blends coverage with the lower priority room");
    c.world.get("carrier").position.x=5;
    advance();
    info=c.acousticInfo();
    check(info["voices"][0]["position"][0]==5 && info["voices"][0]["pan"]>0,
          "child emitter follows the parent transform");
    c.world.setAcousticZone("outside",AcousticZone{.size=Vec3(20),.fade=0,.priority=3,.reverb={.25f}});
    c.world.camera3d.eye.x=0;
    c.world.camera3d.target.x=0;
    advance();
    check(c.acousticInfo()["wet"]==.5,"equal priority zones share coverage");
    for (int i=0;i<5;++i) {
        const auto id="dynamic"+std::to_string(i), file="assets/"+id+".wav";
        writeBytes(root/file,sound);
        c.world.create(id).position={.5f,0,-2};
        c.world.setEmitter3D(id,Emitter3D{file});
    }
    advance();
    info=c.acousticInfo();
    check(info["loads"]==2 && info["deferred"]==3 && info["bufferBytes"]==96,
          "new files enter in bounded batches");
    advance(6);
    check(c.acousticInfo()["voices"].size()==6,"deferred voices become audible");
    for (int i=0;i<5;++i) c.world.destroy("dynamic"+std::to_string(i));
    c.audio.loop(15,clip,.1f);
    c.audio.reverb({.gain=.125f});
    rejects([&]{ c.audio.loop(16,clip); },"scene slots cannot be leased by game code");
    rejects([&]{ c.audio.stopLoop(16); },"scene slots cannot be stopped by game code");
    for (int i=0;i<255;++i) {
        const auto id="bell"+std::to_string(i);
        c.world.create(id).position={1,0,-4};
        c.world.setEmitter3D(id,Emitter3D{.file=clip,.priority=i});
    }
    rejects([&]{c.world.setEmitter3D("wall",Emitter3D{clip});},"sparse emitter list is bounded");
    for (int i=0;i<20;++i) {
        player.tick();
        info=c.acousticInfo();
        check(info["rays"]<=6 && info["queries"]<=2,"global occlusion budget is per simulation step");
    }
    check(info["voices"].size()==8 && info["culled"]==248 && info["bufferBytes"]==32 &&
          info["gainScale"]<.5f && info["roomOwner"]=="manual" && info["wet"]==.125,
          "virtualization, shared PCM accounting and manual reverb ownership");
    for (const auto& v:info["voices"])
        check(v["slot"]>=16 && v["priority"]>=247 && !v["pending"].get<bool>(),"prioritized voices win their probes");
    const auto loops=player.inspect()["audio"]["loops"];
    check(loops.size()==9 && loops.at(0)["slot"]==15,"manual score and eight ambient channels coexist");
    player.reset();
    info=player.context().acousticInfo();
    check(info["roomOwner"]=="zone" && info["wet"]==.75 && info["voices"].size()==1,
          "new session releases the old score's reverb ownership");
    auto broken=description;
    broken["entities"][1]["emitter3d"]={{"file","assets/absent.ogg"},{"enabled",false}};
    writeJsonFile(root/"scenes/hall.json",broken);
    const auto before=player.inspect();
    const auto rejected=player.control({{"op","reload"},{"trackAudio",true}});
    check(!rejected["ok"].get<bool>() && rejected["audioEvents"].empty() &&
          player.inspect()["generation"]==before["generation"] && player.context().acousticInfo()==info,
          "bad inactive emitter cannot disturb the current soundscape");
    player.stop();

    Sound wetOnly(assets);
    wetOnly.reverb({1,2,.5f,0},0);
    wetOnly.play("ping.wav",1,0,1,{AudioBus::Effects,1,0,0});
    std::array<float,12000> samples{};
    wetOnly.mix(samples.data(),samples.size()/2);
    check(std::all_of(samples.begin(),samples.begin()+1486,[](float x){return x==0;}) &&
          std::any_of(samples.begin()+1486,samples.end(),[](float x){return std::abs(x)>.001f;}),
          "zero direct gain still sends the full signal to the room");
    rejects([&]{ wetOnly.play("ping.wav",1,0,1,{AudioBus::Effects,1,0,1.1f}); },"invalid direct gain");
}
