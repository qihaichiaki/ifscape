#include "audio.hpp"
#include "miniaudio_config.h"
#include <algorithm>
#include <cmath>
#include <stdexcept>
#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#endif

namespace ifscape {
namespace {
float clamp(float x) { return std::clamp(x,0.f,1.f); }
#ifdef __EMSCRIPTEN__
// Web Audio schedules whole clips independently of browser rendering cadence.
// Clip keys are stable map node addresses until this Sound instance is destroyed.
EM_JS(int, audioOpen, (uintptr_t id), {
    try {
        if (!Module.audioContext) Module.audioContext = new AudioContext();
        const ctx = Module.audioContext;
        ctx.resume();
        if (!Module.mixers) Module.mixers = new Map();
        if (!Module.mixers.has(id)) {
            const gain = ctx.createGain();
            gain.connect(ctx.destination);
            Module.mixers.set(id, {gain:gain, clips:new Map(), song:null, active:new Set()});
        }
        return 1;
    } catch (e) { console.warn("Web Audio",e); return 0; }
});
EM_JS(void, audioClose, (uintptr_t id), {
    const m = Module.mixers.get(id);
    for (const source of m.active) source.stop();
    m.gain.disconnect();
    Module.mixers.delete(id);
});
EM_JS(void, audioVolume, (uintptr_t id, float volume), {
    Module.mixers.get(id).gain.gain.value = volume;
});
EM_JS(void, audioStopMusic, (uintptr_t id), {
    const m = Module.mixers.get(id);
    if (m.song) { m.song.stop(); m.song = null; }
});
EM_JS(void, audioStart, (uintptr_t id, const float* pcm, int frames, int rate,
                        float gain, float pan, int song, int loop), {
    const m = Module.mixers.get(id);
    const ctx = Module.audioContext;
    let buffer = m.clips.get(pcm);
    if (!buffer) {
        buffer = ctx.createBuffer(2,frames,rate);
        for (let channel=0; channel<2; ++channel) {
            const data = buffer.getChannelData(channel);
            let index = (pcm >> 2)+channel;
            for (let i=0; i<frames; ++i,index+=2) data[i] = HEAPF32[index];
        }
        m.clips.set(pcm,buffer);
    }
    const source = ctx.createBufferSource();
    const volume = ctx.createGain();
    const panner = ctx.createStereoPanner();
    volume.gain.value = gain;
    panner.pan.value = pan;
    source.buffer = buffer;
    source.loop = !!loop;
    if (song) { if (m.song) m.song.stop(); m.song = source; }
    if (m.active.size>=32 && !song) {
        for (const s of m.active) { if (s!==m.song) { s.stop(); m.active.delete(s); break; } }
    }
    m.active.add(source);
    source.onended = () => { m.active.delete(source); if (m.song===source) m.song=null; };
    source.connect(volume).connect(panner).connect(m.gain);
    source.start();
});
#else
void mixerCallback(ma_device* device,void* out,const void*,ma_uint32 frames) {
    static_cast<Sound*>(device->pUserData)->mix(static_cast<float*>(out),frames);
}
#endif
} // namespace

struct Sound::Device {
#ifdef __EMSCRIPTEN__
    uintptr_t id{};
    ~Device() { if (id) audioClose(id); }
#else
    ma_device device{};
    bool ready = false;
    ~Device() { if (ready) ma_device_uninit(&device); }
#endif
};
Sound::Sound(Assets& assets) : assets_(assets) {}
Sound::~Sound() {
    // The native callback must join before voices or their samples disappear.
    output_.reset();
}
void Sound::preload(const std::string& file) {
    if (clips_.contains(file)) return;
    const auto& raw = assets_.bytes(file);
    ma_decoder_config conf = ma_decoder_config_init(ma_format_f32,2,rate);
    ma_uint64 frames = 0;
    void* pcm = nullptr;
    if (ma_decode_memory(raw.data(),raw.size(),&conf,&frames,&pcm)!=MA_SUCCESS || !pcm || !frames)
        throw std::runtime_error("cannot decode WAV: "+file);
    std::unique_ptr<float,void(*)(float*)> samples(static_cast<float*>(pcm),[](float* p){ ma_free(p,nullptr); });
    Clip clip;
    clip.pcm.assign(samples.get(),samples.get()+frames*2);
    decodedBytes_ += clip.pcm.size()*sizeof(float);
    clips_.emplace(file,std::move(clip));
}
bool Sound::activate(bool silentMonitor) {
#ifdef __EMSCRIPTEN__
    if (output_) return audioOpen(output_->id)!=0;
    const auto id = reinterpret_cast<uintptr_t>(this);
    if (!audioOpen(id)) return false;
    output_ = std::make_unique<Device>();
    output_->id = id;
    audioVolume(id,master_);
    if (music_.clip) {
        const auto& data = music_.clip->pcm;
        audioStart(id,data.data(),int(data.size()/2),rate,music_.left,0,1,music_.loop);
    }
#else
    if (output_) return true;
    silentMonitor_=silentMonitor;
    auto dev = std::make_unique<Device>();
    auto cfg = ma_device_config_init(ma_device_type_playback);
    cfg.playback.format = ma_format_f32;
    cfg.playback.channels = 2;
    cfg.sampleRate = rate;
    cfg.pUserData = this;
    cfg.dataCallback = mixerCallback;
    if (ma_device_init(nullptr,&cfg,&dev->device)!=MA_SUCCESS) return false;
    dev->ready = true;
    if (ma_device_start(&dev->device)!=MA_SUCCESS) return false;
    output_ = std::move(dev);
#endif
    return true;
}
void Sound::play(const std::string& file,float gain,float pan) {
    preload(file); ++requests_;
    const auto& clip = clips_.at(file);
    gain = clamp(gain); pan = std::clamp(pan,-1.f,1.f);
#ifdef __EMSCRIPTEN__
    if (output_) audioStart(output_->id,clip.pcm.data(),int(clip.pcm.size()/2),rate,gain,pan,0,0);
#endif
    const std::lock_guard guard(lock_);
    effects_[next_++ % effects_.size()] = {&clip,0,gain*clamp(1-pan),gain*clamp(1+pan),false};
}
void Sound::spatial(const std::string& file,Vec3 source,Vec3 listener,float gain,float range) {
    const Vec3 delta = source-listener;
    const float radius = std::max(.001f,range);
    play(file,gain*clamp(1-glm::length(delta)/radius),delta.x/radius);
}
void Sound::music(const std::string& file,float gain,bool loop) {
    preload(file); ++requests_;
    const auto& clip = clips_.at(file);
    gain = clamp(gain);
#ifdef __EMSCRIPTEN__
    if (output_) audioStart(output_->id,clip.pcm.data(),int(clip.pcm.size()/2),rate,gain,0,1,loop);
#endif
    const std::lock_guard guard(lock_);
    song_ = file;
    music_ = {&clip,0,gain,gain,loop};
}
void Sound::stopMusic() {
#ifdef __EMSCRIPTEN__
    if (output_) audioStopMusic(output_->id);
#endif
    const std::lock_guard guard(lock_);
    song_.clear(); music_ = {};
}
void Sound::volume(float value) {
    const std::lock_guard guard(lock_);
    master_ = clamp(value);
#ifdef __EMSCRIPTEN__
    if (output_) audioVolume(output_->id,master_);
#endif
}
void Sound::mix(float* out,size_t frames) {
    std::fill(out,out+frames*2,0.f);
    const std::lock_guard guard(lock_);
    auto append = [=](Voice& v) {
        if (!v.clip) return;
        const auto& samples = v.clip->pcm;
        for (size_t i=0;i<frames*2;i+=2) {
            out[i] += samples[v.cursor++]*v.left;
            out[i+1] += samples[v.cursor++]*v.right;
            if (v.cursor==samples.size()) {
                if (!v.loop) { v.clip=nullptr; return; }
                v.cursor=0;
            }
        }
    };
    append(music_);
    for (auto& voice : effects_) append(voice);
    for (size_t i=0;i<frames*2;++i) {
        const float sample=std::clamp(out[i]*master_,-1.f,1.f);
        peak_=std::max(peak_,std::abs(sample));
        out[i]=silentMonitor_?0.f:sample;
    }
    mixedFrames_+=frames;
}
Json Sound::stats() const {
    const std::lock_guard guard(lock_);
    Json status={{"activated",bool(output_)},{"decodedBytes",decodedBytes_},{"clips",clips_.size()},
            {"requests",requests_},{"music",song_},{"volume",master_},{"loop",music_.loop}};
#ifndef __EMSCRIPTEN__
    status["mixedFrames"]=mixedFrames_;
    status["signalPeak"]=peak_;
    status["monitorMuted"]=silentMonitor_;
#endif
    return status;
}
} // namespace ifscape
