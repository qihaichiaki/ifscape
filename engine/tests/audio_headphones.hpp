#pragma once

#ifdef _WIN32
void headphoneTests(Assets& assets, const fs::path& folder) {
    auto pulse = sound;
    std::fill(pulse.begin() + 46, pulse.end(), 0);
    writeBytes(folder / "ear-pulse.wav", pulse);
    std::fill(pulse.begin() + 44, pulse.end(), 0);
    writeBytes(folder / "quiet.wav", pulse);
    auto session = std::make_unique<Sound>(assets);
    auto& audio = *session;
    check(!audio.headphones() && audio.headphones(true) && audio.headphones(), "headphone mode needs Windows HRTF");
    check(audio.stats()["headphones"]["ready"] == 4, "default warm source count");
    rejects([&] { audio.headphones(true, 57); }, "reject excessive HRTF reservation");
    Camera3D camera;
    camera.eye = {0, 0, 0};
    camera.target = {0, 0, -1};
    const auto listen = [&](Vec3 source, bool chunks = false, const char* file = "ear-pulse.wav") {
        audio.spatialFromCamera(file, source, camera, 1, 10);
        std::vector<float> pcm(4096);
        if (chunks) {
            size_t at = 0;
            for (size_t n : {1, 48, 145, 390, 440, 1, 223, 800}) {
                audio.mix(pcm.data() + 2 * at, n);
                at += n;
            }
            check(at == pcm.size() / 2, "test callback lengths");
        } else
            audio.mix(pcm.data(), pcm.size() / 2);
        return pcm;
    };
    const auto energy = [](const auto& pcm, int ear, size_t stop = 2048) {
        double sum = 0;
        for (size_t i = ear; i < stop * 2; i += 2)
            sum += pcm[i] * pcm[i];
        return sum;
    };
    const auto diff = [](const auto& a, const auto& b) {
        double error = 0;
        for (size_t i = 0; i < a.size(); ++i)
            error += std::pow(double(a[i] - b[i]), 2);
        return error;
    };
    const auto left = listen({-1, 0, 0}), right = listen({1, 0, 0});
    check(audio.stats()["headphones"]["ready"] == 2 && audio.headphones(true, 3) &&
              audio.stats()["headphones"]["ready"] == 3,
          "reserve a burst without replacing playing sources");
    check(energy(left, 0) > energy(left, 1) * 2 && energy(right, 1) > energy(right, 0) * 2 && energy(right, 0) > 1e-6,
          "binaural head shadow and contralateral arrival");
    check(energy(right, 1, 480) > .5 * energy(right, 1), "impact must not wait for the next DSP block");
    check(diff(left, listen({-1, 0, 0}, true)) < 1e-6, "fixed HRTF processing independent of device periods");
    check(diff(listen({0, 0, -1}), listen({0, 0, 1})) > .001 && diff(listen({0, 1, 0}), listen({0, -1, 0})) > .001,
          "front/back and elevation survive a centred stereo pan");
    camera.target = {0, 0, 1};
    check(diff(left, listen({1, 0, 0})) < 1e-6, "listener orientation rotates the source");
    const auto silence = listen({1, 0, 0}, true, "quiet.wav");
    check(energy(silence, 0) + energy(silence, 1) < 1e-10, "no previous impulse in a new point source");

    // A rate change may arrive in the middle of a generated block. Volume
    // and the stop ramp must still act on the next delivered sample.
    audio.loopFromCamera(1, "ping.wav", {1, 0, 0}, camera, .5f, 10, 1.25f, 0);
    std::vector<float> out(2 * 4096);
    audio.mix(out.data(), 701);
    auto state = audio.replayVoices().at(0);
    check(state["sourceFrame"] == std::fmod(701 * 1.25, 4.), "queued samples are not delivered samples");
    audio.loopFromCamera(1, "ping.wav", {-1, 0, 0}, camera, .5f, 10, .75f, .003f);
    audio.mix(out.data(), 4096);
    const auto info = audio.stats()["headphones"];
    check(info.at("active") == 1 && info.at("failures") == 0, "spatial loop keeps its processor on motion");
    audio.stopLoop(1, 127.f / 48000);
    audio.mix(out.data(), 4096);
    check(energy(out, 0, 127) + energy(out, 1, 127) > 0 &&
              std::all_of(out.begin() + 254, out.end(), [](float v) { return v == 0; }),
          "positioned loop tail retires at its exact fade time");
    audio.collectHeadphones();
    check(audio.stats()["headphones"]["retained"] == 0, "retired sources return their DSP storage on the game thread");
    const auto room = [&](Vec3 source) {
        auto test = std::make_unique<Sound>(assets);
        test->headphones(true);
        test->reverb({1, 3.2f, .42f, .019f}, 0);
        test->spatialFromCamera("ear-pulse.wav", source, camera, 1, 10, 1, {AudioBus::Effects, 1, 0, 0});
        std::vector<float> response(2 * 16384);
        test->mix(response.data(), 16384);
        return response;
    };
    const auto wet = room({0, 0, 1});
    check(energy(wet, 0, 16384) > 1e-6 && wet == room({0, 1, 0}),
          "turning the listener must not recolour the room send");
    audio.play("ping.wav", .5f, -1, 1);
    audio.mix(out.data(), 4);
    check(out[0] == .25f && out[1] == 0, "ordinary stereo playback bypasses HRTF");
    check(!audio.headphones(false) && !audio.headphones(), "headphone mode can be disabled");
    const auto track = readBytes(pathFromUtf8(TEST_FIXTURES) / "media/pair.ogg");
    writeBytes(folder / "ear-pair.ogg", track);
    auto seek = std::make_unique<Sound>(assets);
    seek->headphones(true);
    seek->spatialFromCamera("ear-pair.ogg", {0, 0, 1}, camera, .7f, 10, 1.5f);
    seek->skipReplayTick();
    check(seek->replayVoices().at(0).at("sourceFrame") == 1200, "silent replay prefix overrides prepared audio");
    seek->mix(out.data(), 4096);
    check(energy(out, 0) > 1e-5 && energy(out, 1) > 1e-5, "pitched Vorbis point source remains audible after seeking");
    seek->loopFromCamera(3, "ear-pair.ogg", {0, 1, 0}, camera, .2f, 10, 1.25f, 0);
    seek->mix(out.data(), 513);
    const auto phase = seek->replayVoices()[0].at("sourceFrame");
    seek->headphones(false);
    check(seek->replayVoices()[0].at("sourceFrame") == phase, "switching output mode preserves loop phase");
    const auto change = [&](bool from, bool toggle) {
        auto session = std::make_unique<Sound>(assets);
        if (from)
            session->headphones(true);
        session->loopFromCamera(3, "ear-pair.ogg", {1, 0, 0}, camera, .5f, 10, 1, 0);
        session->mix(out.data(), 643);
        if (toggle)
            session->headphones(!from);
        std::vector<float> pcm(2 * 2048);
        session->mix(pcm.data(), 2048);
        session->collectHeadphones();
        check(session->stats()["headphones"]["active"] == unsigned(from != toggle),
              "output transition releases the old path on completion");
        return pcm;
    };
    const auto stereo = change(false, false), headset = change(true, false);
    const auto on = change(false, true), off = change(true, true);
    check(on.front() == stereo.front() && off.front() == headset.front() &&
              std::equal(stereo.begin() + 2400, stereo.end(), off.begin() + 2400),
          "mode switch begins at the old sample and reaches the other path without a seek");
}
#endif
