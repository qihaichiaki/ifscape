#pragma once

// A 1.28 s stereo pair (375 and 625 Hz) at 22,050 Hz. Its physical page
// boundaries and its loop boundary intentionally miss the 60 Hz clock.
void audioStreamTests(Assets& assets,const fs::path& folder) {
    const auto fixtures=pathFromUtf8(TEST_FIXTURES);
    const auto data=readBytes(fixtures/"media/pair.ogg");
    writeBytes(folder/"pair.OGG",data);
    constexpr size_t length=61440, block=800;
    Sound score(assets);
    Sound::Trace trace;
    score.trace=&trace;
    score.prepare("pair.OGG");
    check(trace.events.size()==1 && trace.events[0]["kind"]=="prepare" &&
          trace.events[0]["file"]=="pair.OGG" && score.replayVoices().empty(),
          "audio preparation is recorded without creating a voice");
    score.trace=nullptr;
    const auto stats=score.stats();
    check(stats.at("pagedFrames")==length && stats.at("pagedClips")==1 &&
          stats.at("decodedBytes")<length*8 && stats.at("decoderBytes")>0,
          "Vorbis keeps bounded native-rate pages and a decoder");
    std::vector<float> mixed((length+block)*2);
    score.music("pair.OGG",1,true);
    score.mix(mixed.data(),137);
    score.mix(mixed.data()+274,length+block-137);
    check(std::equal(mixed.begin(),mixed.begin()+2*block,mixed.begin()+2*length),
          "a Vorbis music loop wraps at the exact frame");
    for (int channel=0;channel<2;++channel) {
        double diff=0;
        for (size_t i=80;i<length-80;++i) {
            const double hz=channel ? 625 : 375;
            const double value=(channel ? .21 : .32)*std::sin(i*2*std::numbers::pi*hz/Sound::rate);
            diff+=std::abs(mixed[2*i+channel]-value);
        }
        check(diff/length<.01,"Vorbis preserves pitch and separate channels");
    }
    score.stopMusic();
    score.play("pair.OGG",1,-1,1.5f);
    score.mix(mixed.data(),length);
    check(std::abs(mixed[100])>.05 &&
          std::all_of(mixed.begin()+2*length*2/3,mixed.begin()+2*length,[](float f){return f==0;}),
          "pitched paged one-shot ends on its logical frame");

    constexpr size_t slowFrames=8*16000;
    Bytes mono(sound.begin(),sound.begin()+44);
    auto word=[&](size_t offset,unsigned value) {
        for (int i=0;i<4;++i) mono[offset+i]=uint8_t(value>>(8*i));
    };
    word(4,36+2*slowFrames); word(24,16000); word(28,32000); word(40,2*slowFrames);
    for (size_t i=0;i<slowFrames;++i) {
        mono.push_back(0);
        mono.push_back(32);
    }
    writeBytes(folder/"long.wav",mono);
    score.loop(0,"long.wav",1,0,1,0);
    score.mix(mixed.data(),length);
    check(score.stats()["pagedClips"]==2 &&
          std::all_of(mixed.begin(),mixed.begin()+2*length,[](float f){return std::abs(f-.25f)<1e-5f;}),
          "long mono PCM is duplicated in pages without breaking continuity");

    Sound linear(assets),seek(assets);
    std::array<float,2*block> tmp{},expected{},actual{};
    for (auto* track:{&linear,&seek}) {
        track->loop(0,"pair.OGG",.43f,.11f,.68f,0);
        track->loop(1,"pair.OGG",0,0,1,0);
        track->music("pair.OGG",.16f,true);
        for (int i=0;i<105;++i) {
            if (i==32) track->loop(0,"pair.OGG",.7f,-.3f,1.35f,.77f);
            if (i==85) track->play("pair.OGG",.37f,.2f,.75f);
            if (i==90) track->loop(1,"pair.OGG",.37f,0,2,.48f);
            if (i==93) track->music("long.wav",.21f,true,.75f);
            if (track==&seek) track->skipReplayTick();
            else track->mix(tmp.data(),block);
        }
    }
    for (int i=0;i<26;++i) {
        linear.mix(expected.data(),block);
        seek.mix(actual.data(),block);
        check(actual==expected,"paged seek restores overlapping, ramping and retiring voices");
    }
    check(seek.stats()["pageFaults"]==0 && linear.stats()["pageFaults"]==0,"no missing audio pages");
    auto bad=data;
    bad[bad.size()/2]^=1;
    writeBytes(folder/"bad.ogg",bad);
    writeBytes(folder/"short.ogg",Bytes(data.begin(),data.end()-2));
    writeBytes(folder/"fake.ogg",sound);
    for (const auto* name:{"bad.ogg","short.ogg","fake.ogg"})
        rejects([&]{score.loop(0,name);},"bad compressed audio is rejected before replacing a slot");
    check(score.stats()["loops"][0]["file"]=="long.wav" && score.clipCount()==2,
          "failed streams preserve the running sound");
}
