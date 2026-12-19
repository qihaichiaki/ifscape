#pragma once

void audioRoomTests(Assets& assets,const fs::path& folder) {
    const auto ui=AudioBus::UI, fx=AudioBus::Effects, music=AudioBus::Music, dialogue=AudioBus::Dialogue;
    Sound routes(assets);
    Audio& api=routes;
    api.bus(music,.25f,0);
    api.bus(dialogue,.75f,0);
    api.bus(ui,.5f,0);
    api.bus(fx,0,0);
    api.music("ping.wav",.5f,true);
    api.loop(0,"ping.wav",.5f,1,1,0,{dialogue});
    api.play("ping.wav",.25f,-1,1,{ui});
    api.play("ping.wav",1);
    float out[64];
    routes.mix(out,4);
    check(out[0]==.125f && out[1]==.25f,"bus gains apply independently to music, loops and effects");
    const auto stats=routes.stats();
    check(stats["buses"]["effects"]["peak"]==0 && stats["buses"]["dialogue"]["peak"]==.1875f &&
          stats["buses"]["music"]["peak"]==.0625f && stats["buses"]["ui"]["peak"]==.0625f,
          "bus meters observe the actual post-fader signal");
    routes.stopLoop(0,0);
    routes.bus(music,.75f,4.f/Sound::rate);
    routes.mix(out,2);
    routes.bus(music,0,4.f/Sound::rate);
    routes.mix(out,6);
    check(out[0]==.125f && out[2]==-.09375f && out[8]==0,"interrupted bus ramp retains exact gain");
    rejects([&]{routes.bus(AudioBus(44),1);},"reject unknown bus");
    rejects([&]{routes.bus(fx,1.1f);},"reject excessive fader gain");
    rejects([&]{routes.reverb({.gain=.25f,.decay=0});},"reject nonpositive decay");
    rejects([&]{routes.reverb({.gain=1,.hfRatio=1.01f});},"reject unstable high-frequency ratio");
    rejects([&]{routes.reverb({.gain=1,.preDelay=.13f});},"reject delay beyond ring capacity");
    rejects([&]{routes.loop(0,"ping.wav",.5f,0,1,0,{fx,0,-1});},"reject bad occlusion");
    rejects([&]{routes.play("ping.wav",1,0,1,{fx,2});},"reject excessive send");
    constexpr float nan=std::numeric_limits<float>::quiet_NaN();
    rejects([&]{routes.play("ping.wav",nan);},"reject non-finite gain before the feedback network");
    rejects([&]{routes.play("ping.wav",.2f,nan);},"reject non-finite balance");
    rejects([&]{routes.music("ping.wav",nan,true);},"reject non-finite music gain");
    rejects([&]{routes.volume(nan);},"reject non-finite master gain");

    Sound wall(assets);
    wall.loop(0,"ping.wav",1,0,1,0,{fx});
    wall.mix(out,6);
    check(out[0]==.5f,"unoccluded source plays unfiltered");
    wall.loop(0,"ping.wav",1,0,1,.1f,{fx,.5f,1});
    for (int i=0;i<3;++i) wall.skipReplayTick();
    const auto half=wall.replayVoices().at(0);
    check(half["occlusion"]==.5f && half["send"]==.25f && half["sourceFrame"]==2,
          "occlusion and send follow the replay cursor");
    Sound retire(assets);
    retire.loop(0,"ping.wav",1,0,1,0,{fx});
    retire.loop(0,"ping.wav",1,0,1,.1f,{fx,.5f,1});
    for (int i=0;i<3;++i) retire.skipReplayTick();
    retire.stopLoop(0,.3f);
    for (int i=0;i<6;++i) retire.skipReplayTick();
    const auto fading=retire.replayVoices().at(0);
    check(fading["kind"]=="loopTail" && fading["send"]==.25f && fading["occlusion"]==.5f,
          "the fading loop keeps the mix heard when the player stopped it");
    wall.mix(out,4);
    check(out[0]>.25f && out[0]<.28f,"occlusion moves smoothly across an uninterrupted loop");
    wall.loop(0,"ping.wav",1,0,1,0,{fx,0,1});
    wall.mix(out,32);
    check(std::abs(out[62])<.02f,"fully occluded high frequencies are strongly attenuated");

    Bytes impulse=sound;
    std::fill(impulse.begin()+46,impulse.end(),0);
    writeBytes(folder/"impulse.wav",impulse);
    Sound tiny(assets),full(assets);
    tiny.play("impulse.wav",1,0,1,{fx,0,1});
    full.play("impulse.wav",1,0,1,{fx,0,1});
    float piece[64];
    tiny.mix(piece,4);
    tiny.mix(piece+8,28);
    full.mix(out,32);
    bool same=piece[8]>0;
    for (size_t i=0;i<64;++i) same&=std::abs(piece[i]-out[i])<1.e-7f;
    check(same,"filter release is independent of the audio callback boundary");
    constexpr size_t length=4*Sound::rate;
    const auto response=[&](Reverb room,float send,float level,float occlusion,bool split) {
        Sound test(assets);
        test.reverb(room,0);
        test.bus(fx,level,0);
        test.play("impulse.wav",1,0,1,{fx,send,occlusion});
        std::vector<float> pcm(2*length);
        for (size_t i=0;i<length;) {
            const auto block=std::min(length-i,split ? size_t(271) : length);
            test.mix(pcm.data()+2*i,block);
            i+=block;
        }
        check(test.replayVoices().empty(),"room response continues after the dry voice has ended");
        return pcm;
    };
    const Reverb hall{1,3.2f,.42f,.019f};
    const auto room=response(hall,1,1,0,false);
    const auto quiet=response(hall,.5f,.5f,1,true);
    const auto dry=response(hall,0,1,0,true);
    check(dry[0]==.5f && dry[1]==.5f &&
          std::all_of(dry.begin()+2,dry.end(),[](float x){return x==0;}),"zero send is exactly dry");
    constexpr size_t first=743+912;
    check(std::all_of(room.begin()+2,room.begin()+2*first,[](float x){return x==0;}) &&
          std::abs(room[2*first])>.001f,"the first reflection respects pre-delay");
    double left=0,right=0,cross=0,late=0;
    float delta=0;
    for (size_t i=first;i<length;++i) {
        const double l=room[2*i],r=room[2*i+1];
        left+=l*l; right+=r*r; cross+=l*r;
        if (i>=Sound::rate) late+=l*l+r*r;
        delta=std::max(delta,std::abs(room[2*i]*.25f-quiet[2*i]));
    }
    check(left>.06 && left<.09 && right>.06 && right<.09 && std::abs(cross)<.003,
          "decorrelated, energy-bounded hall response");
    check(delta<1.e-7f,"room signal is post-bus and pre-occlusion across arbitrary device block sizes");
    const auto roof=response({1,.58f,.5f,.021f},1,1,0,true);
    double outdoor=0;
    for (size_t i=2*Sound::rate;i<roof.size();++i) outdoor+=double(roof[i])*roof[i];
    check(late>.00001 && outdoor<late*.0001,"the outdoor return fades well before the long hall");
}
