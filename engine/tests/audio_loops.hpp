#pragma once

// Included by core_tests.cpp after effectRateTests has written its tones.
void audioLoopTests(Assets& assets,const fs::path& folder) {
    using namespace ifscape;
    constexpr float ramp=4.f/Sound::rate;
    float pcm[32]{};
    Camera3D listener;
    listener.eye={0,0,0}; listener.target={0,0,-1};
    Sound scene(assets);
    Audio& api=scene;
    api.spatialFromCamera("ping.wav",{1,0,0},listener,1,2);
    scene.mix(pcm,4);
    check(pcm[0]==0 && pcm[1]==.25f,"listener looks forward with source at right");
    listener.target.z=1;
    api.spatialFromCamera("ping.wav",{1,0,0},listener,1,2);
    scene.mix(pcm,4);
    check(pcm[0]==.25f && pcm[1]==0,"listener yaw changes the stereo image");
    api.spatialFromCamera("ping.wav",listener.eye,listener);
    scene.mix(pcm,4);
    check(pcm[0]==.5f && pcm[1]==.5f,"coincident camera and sound are centered");
    api.spatialFromCamera("ping.wav",{4,0,0},listener,1,2);
    scene.mix(pcm,4);
    check(pcm[0]==0 && pcm[1]==0,"sound is silent beyond its radius");
    api.loopFromCamera(0,"ping.wav",{1,0,0},listener,1,2,1,0);
    scene.mix(pcm,3);
    check(pcm[0]==.25f && pcm[1]==0,"moving emitter shares camera panning");
    api.loopFromCamera(0,"ping.wav",{-1,0,0},listener,1,2,1,0);
    scene.mix(pcm,3);
    check(pcm[0]==0 && pcm[1]==-.25f,"repositioning an emitter preserves phase");
    api.stopLoop(0,0);
    listener.up=listener.target;
    rejects([&]{api.spatialFromCamera("ping.wav",{1,0,0},listener);},"degenerate camera basis");

    Sound soundscape(assets);
    Sound::Trace calls;
    soundscape.trace=&calls;
    soundscape.loop(0,"ping.wav",1,1,1,ramp);
    soundscape.mix(pcm,3);
    check(pcm[0]==0 && pcm[1]==0 && pcm[3]==-.125f && pcm[5]==.25f,"loop enters from silence");
    soundscape.loop(0,"ping.wav",1,1,1,ramp);
    soundscape.mix(pcm,3);
    check(pcm[1]==-.375f && pcm[3]==.5f && calls.events.size()==1,"same command preserves phase and ramp");
    soundscape.loop(0,"ping.wav",1,-1,1,ramp);
    soundscape.mix(pcm,2);
    check(pcm[0]==0 && pcm[1]==.5f && pcm[2]==-.125f && pcm[3]==-.375f,"cross the stereo field smoothly");
    soundscape.stopLoop(0,ramp);
    soundscape.mix(pcm,6);
    check(pcm[0]==.25f && pcm[1]==.25f && pcm[4]==.125f && pcm[5]==.125f &&
          pcm[8]==0 && pcm[9]==0 && soundscape.replayVoices().empty(),"interrupt a ramp without a discontinuity");
    soundscape.loop(0,"ping.wav",1,-1,1,0);
    soundscape.loop(0,"tone.wav",1,1,1,ramp);
    const auto pending=soundscape.replayVoices();
    check(pending.size()==2 && pending[1]["kind"]=="loopTail","crossfade slot replacement");
    soundscape.mix(pcm,6);
    check(pcm[0]==.5f && pcm[4]==.25f && pcm[8]==0 && pcm[9]>.05f,"new and outgoing files play together");
    soundscape.stopLoop(0,1);
    soundscape.stopLoop(0,0);
    check(soundscape.replayVoices().empty(),"immediate stop clears an outgoing tail");
    for (unsigned i=0;i<Audio::maxLoops;++i) soundscape.loop(i,"ping.wav",.05f,0,1,0);
    for (int i=0;i<40;++i) soundscape.play("tone.wav",0);
    soundscape.mix(pcm,6);
    check(std::abs(pcm[0]-.4f)<1.e-6f && soundscape.stats()["loops"].size()==Audio::maxLoops,
          "loop slots do not compete with the one-shot pool");
    rejects([&]{soundscape.loop(Audio::maxLoops,"ping.wav");},"loop slot upper limit");
    rejects([&]{soundscape.stopLoop(Audio::maxLoops);},"stop slot upper limit");
    rejects([&]{soundscape.loop(0,"ping.wav",1,0,0);},"zero loop rate");
    rejects([&]{soundscape.loop(0,"ping.wav",1,0,1,-1);},"negative loop ramp");
    rejects([&]{soundscape.stopLoop(0,61);},"loop fade exceeds one minute");
    rejects([&]{soundscape.loop(0,"ping.wav",1,std::numeric_limits<float>::infinity());},"non-finite loop pan");
    rejects([&]{soundscape.loop(0,"map.json");},"invalid file cannot replace a slot");
    check(soundscape.stats()["loops"].size()==Audio::maxLoops,"preserve loops after failed requests");

    // Compare resampling across clip boundaries and seeks, including a partially
    // elapsed rate change and a stop during a crossfade.
    Sound sequential(assets),seek(assets);
    constexpr size_t frames=Sound::rate/60;
    std::array<float,frames*2> actual{},expected{};
    for (auto* mixer:{&sequential,&seek}) {
        mixer->loop(0,"tone.wav",1,0,.5f,0);
        mixer->loop(1,"tone.wav",.5f,1,1.125f,.2f);
        for (unsigned i=0;i<19;++i) {
            if (i==9) mixer->loop(0,"tone.wav",.3f,-.7f,2.f,.4f);
            if (i==12) mixer->loop(1,"high.wav",.1f,.3f,.8f,.6f);
            if (i==17) mixer->stopLoop(1,.1f);
            if (mixer==&seek) mixer->skipReplayTick();
            else mixer->mix(expected.data(),frames);
        }
    }
    const auto voices=seek.replayVoices();
    check(voices.size()==2 && voices[0]["rampFrames"]==11200 && voices[1]["rampFrames"]==3200 &&
          std::abs(voices[0]["sourceFrame"].get<double>()-499.6875)<.001,
          "seek integrates loop rate ramps and wraps the source phase");
    seek.mix(actual.data(),frames);
    sequential.mix(expected.data(),frames);
    float error=0;
    for (size_t i=0;i<expected.size();++i) error=std::max(error,std::abs(expected[i]-actual[i]));
    check(error<1.e-6f && seek.stats()["mixedFrames"]==frames,"silent seek re-enters at the mixed signal");
    Sound pitched(assets);
    pitched.loop(0,"tone.wav",1,-1,1.5f,0);
    for (int block=0;block<10;++block) {
        pitched.mix(actual.data(),frames);
        for (size_t i=0;i<frames;++i) {
            const double phase=double(frames*block+i)*1.5/100.;
            check(std::abs(actual[2*i]-.25*std::sin(2*std::numbers::pi*phase))<.002 &&
                  actual[2*i+1]==0,"fractional playback loops continuously");
        }
    }
    pitched.loop(0,"high.wav",1,0,2,0);
    pitched.mix(actual.data(),frames);
    check(std::all_of(actual.begin(),actual.end(),[](float x){return std::abs(x)<.01f;}),
          "pitched loop low-pass filter rejects aliased frequencies");

    // Use an ordinary Lua game to exercise the public binding and diagnostics.
    const auto root=folder/"sound-loop";
    writeBytes(root/"assets/ping.wav",sound);
    writeJsonFile(root/"game.json",Json::parse(R"({"id":"test","width":320,"height":180,
        "scene":"scenes/main.json","script":"assets/scripts/main.lua"})"));
    writeJsonFile(root/"scenes/main.json",Json::parse(R"({"name":"ambience","entities":[]})"));
    const std::string code=R"lua(
        return {start=function(c)
            c.volume(.8)
            c.spatial("assets/ping.wav",0,0,0,.5,20,1.2)
            c.loop(3,"assets/ping.wav",.4,.2,.7,.06)
        end,update=function(c)
            c.spatialLoop(3,"assets/ping.wav",8,4,8,.5,16)
            c.stopLoop(3,.2)
        end}
    )lua";
    writeBytes(root/"assets/scripts/main.lua",Bytes(code.begin(),code.end()));
    Runtime app({root},{},true);
    app.start();
    const auto audio=app.inspect().at("audio");
    check(audio["loops"].size()==1 && audio["loops"][0]["slot"]==3 &&
          audio["requests"]==2 && audio["volume"]==.8f,"Lua starts a loop and plays a spatial cue");
    app.tick();
    check(app.inspect()["audio"]["loops"].empty() && app.inspect()["audio"]["requests"]==3,
          "Lua repositions and retires a loop");
}
