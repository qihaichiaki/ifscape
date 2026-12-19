#pragma once

void soundBankTests(Assets& assets,const fs::path& folder) {
    for (auto name:{"stone1","stone2","stone3","steel1","steel2","air","drums"})
        writeBytes(folder/"assets"/(std::string(name)+".wav"),sound);
    const Json source=Json::parse(R"({
        "version":1,
        "events":{
            "step":{"files":["assets/stone1.wav","assets/stone2.wav","assets/stone3.wav"],
                    "gain":[0.25,0.5],"rate":[0.95,1.05],"cooldown":2,"range":10,"send":0.25,
                    "surfaces":{"metal":{"files":["assets/steel1.wav","assets/steel2.wav"],
                                         "mode":"sequence","send":0.5,"panScale":0.5}}},
            "hint":{"files":"assets/air.wav","bus":"dialogue","cooldown":9}
        },
        "scenes":{
            "hall":{"fade":0,"layers":{"air":{"file":"assets/air.wav","slot":5,"gain":[0.5,0.25]},
                                       "drums":{"file":"assets/drums.wav","slot":7,"gain":[0,0.5]}}},
            "tower":{"layers":{"air":{"file":"assets/air.wav","slot":5,"gain":0.25},
                               "echo":{"file":"assets/air.wav","slot":8,"gain":0.15}}},
            "coda":{"layers":{"air":{"file":"assets/air.wav","slot":5,"restart":true}}}
        }
    })");
    Sound audio(assets);
    Context c(audio);
    c.reseed(972);
    c.world.camera3d.eye={0,0,0};
    c.world.camera3d.target={0,0,-1};
    c.world.create("bridge").properties["surface"]="metal";
    Sound::Trace trace;
    audio.trace=&trace;
    SoundBank bank;
    rejects([&]{ bank.play(c,"step"); },"bare bank has no events");
    bank.define(c,source);
    check(bank.inspect().at("files")==7 && audio.clipCount()==7,"bank owns unique media references");
    std::vector<Json> order;
    for (unsigned run=0;run<2;++run) {
        c.frame=0;
        c.reseed(972);
        const auto expected=c.random();
        c.reseed(972);
        bank.define(c,source);
        std::set<int> chosen;
        int previous=0;
        for (size_t i=0;i<360;++i) {
            c.frame+=2;
            if (run) {
                bank.play(c,"hint");
                SoundOptions quiet;
                quiet.gain=0;
                check(!bank.play(c,"step",quiet),"muted steps do not draw a variant");
                quiet.gain=1;
                quiet.position=Vec3(10,0,0);
                check(!bank.play(c,"step",quiet),"distance rejection ignores variant history");
            }
            check(bank.play(c,"step"),"step admitted");
            const auto& cue=trace.events.back();
            const int index=cue.at("variant");
            check(index!=previous && chosen.insert(index).second,"shuffle with no repeated boundary");
            previous=index;
            if ((i+1)%3==0) chosen.clear();
            if (run) {
                check(cue==order.at(i),"sound variation is independent of unrelated and skipped cues");
                ++c.frame;
                check(!bank.play(c,"step"),"cooldown rejects early retriggers");
                --c.frame;
            } else order.push_back(cue);
        }
        check(expected==c.random(),"sound bank does not advance gameplay RNG");
    }
    SoundOptions foot;
    foot.floor="bridge";
    foot.emitter="courier";
    foot.position=Vec3(5,0,0);
    foot.occlusion=.5f;
    check(bank.play(c,"step",foot) && trace.events.back()["gain"]==bank.lastGain() &&
          !bank.play(c,"step",foot) && bank.lastGain()==0,"per-emitter cooldown and level feedback");
    const auto& first=trace.events.back();
    check(first.at("file")=="assets/steel1.wav" && first.at("surface")=="metal" &&
          first.at("pan")==.5 && first.at("send")==.5 && first.at("occlusion")==.5 &&
          first.at("gain")>=.125 && first.at("gain")<=.25,"ground material, inherited parameters and spatial routing");
    foot.emitter="watchman";
    check(bank.play(c,"step",foot) && trace.events.back().at("file")=="assets/steel2.wav","ordered variant");
    c.frame+=2;
    foot.surface="unknown";
    check(bank.play(c,"step",foot) && bank.inspect()["last"]["fallback"]==true &&
          trace.events.back().at("send")==.25,"explicit surface overrides ground with a visible fallback");
    check(bank.inspect()["skipped"]["muted"]==360 && bank.inspect()["skipped"]["distance"]==360 &&
          bank.inspect()["skipped"]["cooldown"]>=361,"explain skipped cues");
    rejects([&]{ bank.play(c,"typo"); },"unknown cue");
    foot.rate=0;
    rejects([&]{ bank.play(c,"step",foot); },"reject invalid options");
    Sound loops(assets);
    Context d(loops);
    loops.trace=&trace;
    SoundBank score;
    score.define(d,source);
    loops.loop(14,"assets/steel1.wav",.1f,0,1,0);
    auto n=trace.events.size();
    score.prepare(d,"tower");
    check(trace.events.size()==n+1 && trace.events.back()["soundScene"]=="tower",
          "preparing layers deduplicates media and does not start them");
    score.scene(d,"hall");
    float stereo[8];
    loops.mix(stereo,1);
    n=trace.events.size();
    score.scene(d,"hall");
    check(trace.events.size()==n && score.inspect()["layers"]["drums"]["gain"]==0,"zero gain tracks keep phase");
    score.scene(d,"hall",1);
    check(score.inspect()["layers"]["drums"]["gain"]==.5 && score.inspect()["layers"]["air"]["gain"]==.25,
          "intensity interpolates rising and falling music layers");
    score.layer(d,"drums",.25f,.1f);
    check(trace.events.back()["soundLayer"]=="drums" && trace.events.back()["gain"]==.25,"layer override");
    score.scene(d,"tower",0,0);
    auto voices=loops.replayVoices();
    check(voices.size()==3 && voices[0]["slot"]==5 && voices[0]["sourceFrame"]==1 &&
          voices[1]["slot"]==8 && voices[1]["sourceFrame"]==0,"scene changes retain common phase and retire absent slots");
    score.scene(d,"coda",0,.05f);
    voices=loops.replayVoices();
    check(voices[0]["sourceFrame"]==0 && voices[1]["kind"]=="loopTail" && voices[1]["sourceFrame"]==1,
          "explicit same-file restart preserves an outgoing fade");

    auto bad=[&](const char* key,Json value) {
        auto malformed=source;
        malformed[Json::json_pointer(key)]=std::move(value);
        rejects([&]{ score.define(d,malformed); },"invalid bank must fail before replacing the active bank");
    };
    for (auto path:{"../ping.wav","assets/../ping.wav","assets//ping.wav","assets/a./ping.wav",
                    "assets/.secret/ping.wav","assets/a\\ping.wav","assets/folder:stream.wav",
                    "assets/__pycache__/t.wav","assets/stone2.wav","assets/missing.wav","assets/stone1.json"})
        bad("/events/step/files/0",path);
    bad("/events/step/mdoe","sequence");
    bad("/events/step/rate",Json::array({1,.2}));
    bad("/events/step/surfaces/metal/files",Json::array());
    bad("/events/step/gain",std::numeric_limits<float>::quiet_NaN());
    bad("/events/step/cooldown",.5);
    bad("/events/step/send",false);
    bad("/scenes/hall/layers/drums/slot",5);
    bad("/scenes/hall/layers/drums/slot",-1);
    bad("/scenes/hall/layers/drums/slot",16);
    bad("/scenes/coda/layers/air/restart",1);
    bad("/scenes/tower/fade",61);
    bad("/version",2);
    check(score.inspect()["scene"]=="coda" && loops.replayVoices()==voices,
          "failed replacement preserves active scene, voices and ramp phase");
    score.stop(d,0);
    // The retired tower echo finishes the fade requested during coda entry.
    std::array<float,4800> tail{};
    loops.mix(tail.data(),2400);
    voices=loops.replayVoices();
    check(voices.size()==1 && voices.front()["slot"]==14,"stopping a bank leaves foreign slots untouched");
    rejects([&]{ score.layer(d,"air",1); },"layer requires an active scene");
}
