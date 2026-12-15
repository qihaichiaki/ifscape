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
size_t livePcm{};
float clamp(float x) { return std::clamp(x,0.f,1.f); }
uint32_t fadeFrames(float seconds) {
    if (!(seconds>=0 && seconds<=60)) throw std::invalid_argument("music fade must be 0..60 seconds");
    return uint32_t(std::round(double(seconds)*Sound::rate));
}
#ifdef __EMSCRIPTEN__
// Web Audio schedules whole clips independently of browser rendering cadence.
// Clip keys are stable map node addresses until this Sound instance is destroyed.
EM_JS(int, audioOpen, (uintptr_t id, int monitor), {
    try {
        if (!Module.audioContext) Module.audioContext = new AudioContext();
        const ctx = Module.audioContext;
        ctx.resume();
        if (!Module.mixers) Module.mixers = new Map();
        if (!Module.mixers.has(id)) {
            const gain = ctx.createGain();
            const mixer = {gain:gain, clips:new Map(), song:null, active:new Set(), music:new Set()};
            if (monitor) {
                mixer.meter = ctx.createAnalyser();
                mixer.samples = new Float32Array(mixer.meter.fftSize);
                mixer.mute = ctx.createGain();
                mixer.mute.gain.value = 0;
                gain.connect(mixer.meter).connect(mixer.mute).connect(ctx.destination);
            } else gain.connect(ctx.destination);
            Module.mixers.set(id, mixer);
        }
        return 1;
    } catch (e) { console.warn("Web Audio",e); return 0; }
});
EM_JS(void, audioClose, (uintptr_t id), {
    const m = Module.mixers.get(id);
    for (const source of m.active) source.stop();
    m.gain.disconnect();
    if (m.meter) { m.meter.disconnect(); m.mute.disconnect(); }
    Module.mixers.delete(id);
});
#ifndef IFSCAPE_RELEASE
EM_JS(float, audioMeter, (uintptr_t id), {
    const m = Module.mixers.get(id);
    m.meter.getFloatTimeDomainData(m.samples);
    let peak = 0;
    for (const sample of m.samples) peak = Math.max(peak,Math.abs(sample));
    return peak;
});
#endif
EM_JS(void, audioVolume, (uintptr_t id, float volume), {
    Module.mixers.get(id).gain.gain.value = volume;
});
EM_JS(void, audioStopMusic, (uintptr_t id, float fade), {
    const m = Module.mixers.get(id);
    if (!fade) {
        for (const s of m.music) { s.stop(); m.active.delete(s); }
        m.music.clear();
    } else if (m.song) {
        const now = Module.audioContext.currentTime;
        const g = m.song.ifscapeGain;
        const current = g.value;
        g.cancelScheduledValues(now);
        g.setValueAtTime(current,now);
        g.linearRampToValueAtTime(0,now+fade);
        m.song.stop(now+fade);
        if (m.music.size>2) {
            const oldest = m.music.values().next().value;
            oldest.stop();
            m.music.delete(oldest);
            m.active.delete(oldest);
        }
    }
    m.song = null;
});
EM_JS(void, audioStart, (uintptr_t id, const float* pcm, int frames, int rate,
                        float gain, float pan, int song, int loop, float fade), {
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
    // A second transition can arrive before Web Audio renders a quantum.
    // Its outgoing level must not jump to the destination of this ramp.
    volume.gain.value = fade ? 0 : gain;
    panner.pan.value = pan;
    source.buffer = buffer;
    source.loop = !!loop;
    if (song) {
        m.song = source;
        m.music.add(source);
        source.ifscapeGain = volume.gain;
        if (fade) {
            const now = ctx.currentTime;
            volume.gain.setValueAtTime(0,now);
            volume.gain.linearRampToValueAtTime(gain,now+fade);
        }
    }
    if (m.active.size-m.music.size>=32 && !song) {
        for (const s of m.active) { if (!m.music.has(s)) { s.stop(); m.active.delete(s); break; } }
    }
    m.active.add(source);
    source.onended = () => { m.active.delete(source); m.music.delete(source); if (m.song===source) m.song=null; };
    source.connect(volume).connect(panner).connect(m.gain);
    source.start();
});
#endif
} // namespace

struct Sound::Device {
#ifdef __EMSCRIPTEN__
    uintptr_t id{};
    ~Device() { if (id) audioClose(id); }
#else
    ma_device device{};
    bool ready = false;
    Sound* target{};
    std::mutex binding;
    static void callback(ma_device* device,void* out,const void*,ma_uint32 frames) {
        auto& self=*static_cast<Device*>(device->pUserData);
        const std::lock_guard guard(self.binding);
        auto* stereo=static_cast<float*>(out);
        if (self.target) self.target->mix(stereo,frames);
        else std::fill_n(stereo,size_t(frames)*2,0.f);
    }
    ~Device() { if (ready) ma_device_uninit(&device); }
#endif
};
Sound::Sound(Assets& assets,const Sound* reuse) : assets_(assets) {
    if (reuse) {
        clips_=reuse->clips_;
        decodedBytes_=reuse->decodedBytes_;
    }
}
size_t Sound::liveDecodedBytes() { return livePcm; }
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
    if (ma_decode_memory(raw.data(),raw.size(),&conf,&frames,&pcm)!=MA_SUCCESS || !pcm || !frames) {
        if (pcm) ma_free(pcm,nullptr);
        throw std::runtime_error("cannot decode WAV: "+file);
    }
    const size_t count=size_t(frames)*2, bytes=count*sizeof(float);
    livePcm+=bytes;
    Clip clip{std::shared_ptr<const float[]>(static_cast<float*>(pcm),[bytes](float* p){
        ma_free(p,nullptr);
        livePcm-=bytes;
    }),count};
    clips_.emplace(file,std::move(clip));
    decodedBytes_+=bytes;
}
void Sound::transferDevice(Sound& previous) {
#ifndef __EMSCRIPTEN__
    if (!previous.output_) return;
    auto& device=*previous.output_;
    const std::lock_guard guard(device.binding);
    silentMonitor_=previous.silentMonitor_;
    device.target=this;
    output_=std::move(previous.output_);
#else
    (void)previous; // Web Audio shares one AudioContext, with separate per-session voices.
#endif
}
void Sound::CloseDevice::operator()(Device* device) const { delete device; }
Sound::Output Sound::prepareOutput() {
    Output dev(new Device);
#ifndef __EMSCRIPTEN__
    // miniaudio leaves a new output stopped. Start the callback only once
    // the destination session has committed and its monitor mode is set.
    auto cfg = ma_device_config_init(ma_device_type_playback);
    cfg.playback.format = ma_format_f32;
    cfg.playback.channels = 2;
    cfg.sampleRate = rate;
    cfg.pUserData = dev.get();
    cfg.dataCallback = Device::callback;
    dev->ready = ma_device_init(nullptr,&cfg,&dev->device)==MA_SUCCESS;
#endif
    return dev;
}
bool Sound::activate(bool silentMonitor,Output prepared) {
#ifdef __EMSCRIPTEN__
    if (output_) return audioOpen(output_->id,silentMonitor_)!=0;
    const auto id = reinterpret_cast<uintptr_t>(this);
    if (!audioOpen(id,silentMonitor)) return false;
    silentMonitor_=silentMonitor;
    output_=prepared?std::move(prepared):prepareOutput();
    output_->id = id;
    audioVolume(id,master_);
    if (music_.clip) {
        const auto& clip = *music_.clip;
        audioStart(id,clip.pcm.get(),int(clip.samples/2),rate,music_.left,0,1,music_.loop,
                   float(music_.duration)/rate);
    }
#else
    if (output_) return true;
    silentMonitor_=silentMonitor;
    auto dev=prepared?std::move(prepared):prepareOutput();
    if (!dev->ready) return false;
    {
        const std::lock_guard guard(dev->binding);
        dev->target=this;
    }
    if (ma_device_start(&dev->device)!=MA_SUCCESS) return false;
    output_ = std::move(dev);
#endif
    return true;
}
void Sound::play(const std::string& file,float gain,float pan) {
    preload(file); ++requests_;
    const auto& clip = clips_.at(file);
    gain = clamp(gain); pan = std::clamp(pan,-1.f,1.f);
#ifndef IFSCAPE_RELEASE
    if (trace) trace->push({{"kind","play"},{"file",file},{"gain",gain},{"pan",pan}});
#endif
#ifdef __EMSCRIPTEN__
    if (output_) audioStart(output_->id,clip.pcm.get(),int(clip.samples/2),rate,gain,pan,0,0,0);
#endif
    const std::lock_guard guard(lock_);
    effects_[next_++ % effects_.size()] = {&clip,0,gain*clamp(1-pan),gain*clamp(1+pan),false};
}
void Sound::spatial(const std::string& file,Vec3 source,Vec3 listener,float gain,float range) {
    const Vec3 delta = source-listener;
    const float radius = std::max(.001f,range);
    play(file,gain*clamp(1-glm::length(delta)/radius),delta.x/radius);
}
void Sound::retireMusic(uint32_t frames) {
    // At most two older tracks may be audible during rapid room changes.
    // Start a new ramp at the current sample gain, even mid-fade.
    if (!frames) tails_={};
    else if (music_.clip) {
        if (tails_[1].clip) tails_[0]=tails_[1];
        auto& old=tails_[1];
        old=music_;
        old.envelopeStart=old.envelope();
        old.duration=frames;
        old.elapsed=0;
        old.outgoing=true;
    }
    music_={};
}
void Sound::music(const std::string& file,float gain,bool loop,float fadeSeconds) {
    const auto frames=fadeFrames(fadeSeconds);
    preload(file); ++requests_;
    const auto& clip = clips_.at(file);
    gain = clamp(gain);
#ifndef IFSCAPE_RELEASE
    if (trace) {
        Json cue={{"kind","music"},{"file",file},{"gain",gain},{"loop",loop}};
        if (frames) cue["fade"]=float(frames)/rate;
        trace->push(std::move(cue));
    }
#endif
#ifdef __EMSCRIPTEN__
    if (output_) {
        audioStopMusic(output_->id,float(frames)/rate);
        audioStart(output_->id,clip.pcm.get(),int(clip.samples/2),rate,gain,0,1,loop,float(frames)/rate);
    }
#endif
    const std::lock_guard guard(lock_);
    retireMusic(frames);
    song_ = file;
    music_ = {&clip,0,gain,gain,loop,0,frames};
}
void Sound::stopMusic(float fadeSeconds) {
    const auto frames=fadeFrames(fadeSeconds);
#ifndef IFSCAPE_RELEASE
    if (trace) {
        Json cue={{"kind","stopMusic"}};
        if (frames) cue["fade"]=float(frames)/rate;
        trace->push(std::move(cue));
    }
#endif
#ifdef __EMSCRIPTEN__
    if (output_) audioStopMusic(output_->id,float(frames)/rate);
#endif
    const std::lock_guard guard(lock_);
    song_.clear();
    retireMusic(frames);
}
void Sound::volume(float value) {
    const std::lock_guard guard(lock_);
    master_ = clamp(value);
#ifndef IFSCAPE_RELEASE
    if (trace) trace->push({{"kind","volume"},{"gain",master_}});
#endif
#ifdef __EMSCRIPTEN__
    if (output_) audioVolume(output_->id,master_);
#endif
}
void Sound::mix(float* out,size_t frames) {
    std::fill(out,out+frames*2,0.f);
    const std::lock_guard guard(lock_);
    auto append = [=](Voice& v) {
        if (!v.clip) return;
        const auto* samples = v.clip->pcm.get();
        for (size_t i=0;i<frames*2;i+=2) {
            const float level=v.envelope();
            out[i] += samples[v.cursor++]*v.left*level;
            out[i+1] += samples[v.cursor++]*v.right*level;
            if (v.duration && ++v.elapsed==v.duration) {
                if (v.outgoing) { v.clip=nullptr; return; }
                v.duration=0;
            }
            if (v.cursor==v.clip->samples) {
                if (!v.loop) { v.clip=nullptr; return; }
                v.cursor=0;
            }
        }
    };
    append(music_);
    for (auto& tail:tails_) append(tail);
    for (auto& voice : effects_) append(voice);
    for (size_t i=0;i<frames*2;++i) {
        const float sample=std::clamp(out[i]*master_,-1.f,1.f);
        peak_=std::max(peak_,std::abs(sample));
        out[i]=silentMonitor_?0.f:sample;
    }
    mixedFrames_+=frames;
}
#if defined(__EMSCRIPTEN__) && !defined(IFSCAPE_RELEASE)
void Sound::sampleMonitor() {
    if (output_ && silentMonitor_) peak_=std::max(peak_,audioMeter(output_->id));
}
#endif
Json Sound::stats() const {
    const std::lock_guard guard(lock_);
    Json status={{"activated",bool(output_)},{"decodedBytes",decodedBytes_},{"clips",clips_.size()},
            {"requests",requests_},{"music",song_},{"volume",master_},{"loop",music_.loop}};
#ifndef __EMSCRIPTEN__
    status["mixedFrames"]=mixedFrames_;
    status["signalPeak"]=peak_;
    status["monitorMuted"]=silentMonitor_;
#elif !defined(IFSCAPE_RELEASE)
    if (silentMonitor_) {
        status["sampledPeak"]=peak_;
        status["monitorMuted"]=true;
    }
#endif
    return status;
}
} // namespace ifscape
