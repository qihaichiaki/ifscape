#include "audio.hpp"
#include "miniaudio_config.h"
#include <algorithm>
#include <cmath>
#include <numbers>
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
EM_JS(void, audioPrepare, (), {
    if (Module.audioContext || typeof AudioContext==='undefined') return;
    try {
        // Some browsers synchronously query the output device during construction.
        // No mixer, destination connection or playback until the first gesture.
        const ctx = new AudioContext();
        Module.audioContext = ctx;
        ctx.suspend().catch(()=>{});
    } catch (_) { /* A browser may require construction inside the gesture. */ }
});
EM_JS(int, audioOpen, (uintptr_t id, int monitor), {
    try {
        if (!Module.audioContext || Module.audioContext.state==='closed') Module.audioContext = new AudioContext();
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
                // Keep the original mono measurement. Opposite polarities
                // can cancel in that mix even if one channel is clipping.
                mixer.channels = [ctx.createAnalyser(),ctx.createAnalyser()];
                mixer.split = ctx.createChannelSplitter(2);
                gain.connect(mixer.split);
                mixer.channels.forEach((node,n)=>{
                    mixer.split.connect(node,n);
                    node.connect(mixer.mute);
                });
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
    if (m.meter) {
        m.meter.disconnect();
        m.split.disconnect();
        for (const node of m.channels) node.disconnect();
        m.mute.disconnect();
    }
    Module.mixers.delete(id);
});
#ifndef IFSCAPE_RELEASE
EM_JS(float, audioMeter, (uintptr_t id, float* channels), {
    const m = Module.mixers.get(id);
    const read = node => {
        node.getFloatTimeDomainData(m.samples);
        let peak = 0;
        for (const sample of m.samples) peak = Math.max(peak,Math.abs(sample));
        return peak;
    };
    for (let i=0;i<2;i++) {
        const index=(channels>>2)+i;
        HEAPF32[index]=Math.max(HEAPF32[index],read(m.channels[i]));
    }
    return read(m.meter);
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
                        float gain, float pan, int song, int loop, float fade, float speed,
                        double offset, float initial), {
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
    // A second transition can arrive before Web Audio renders a quantum.
    // Its outgoing level must not jump to the destination of this ramp.
    volume.gain.value = fade ? initial : gain;
    source.buffer = buffer;
    source.playbackRate.value = speed;
    source.loop = !!loop;
    if (song) {
        // A resumed outgoing tail belongs to the music bus but must not
        // replace the current song on the next transition.
        if (song===1) m.song = source;
        m.music.add(source);
        source.ifscapeGain = volume.gain;
        if (fade) {
            const now = ctx.currentTime;
            volume.gain.setValueAtTime(initial,now);
            volume.gain.linearRampToValueAtTime(gain,now+fade);
        }
    }
    if (m.active.size-m.music.size>=32 && !song) {
        for (const s of m.active) { if (!m.music.has(s)) { s.stop(); m.active.delete(s); break; } }
    }
    m.active.add(source);
    source.connect(volume);
    // PCM has already been decoded to stereo. A StereoPannerNode would
    // feed the opposite channel into the louder side and change its level.
    let balance;
    if (pan) {
        const side=pan>0?0:1, split=ctx.createChannelSplitter(2);
        const trim=ctx.createGain(), merge=ctx.createChannelMerger(2);
        trim.gain.value=1-Math.abs(pan);
        volume.connect(split);
        split.connect(trim,side);
        trim.connect(merge,0,side);
        split.connect(merge,1-side,1-side);
        merge.connect(m.gain);
        balance=[split,trim,merge];
    } else volume.connect(m.gain);
    source.onended = () => {
        m.active.delete(source); m.music.delete(source);
        if (m.song===source) m.song=null;
        source.disconnect(); volume.disconnect();
        if (balance) for (const node of balance) node.disconnect();
    };
    source.start(0,offset);
    if (song===2) source.stop(ctx.currentTime+fade);
});
#endif
} // namespace

#ifndef __EMSCRIPTEN__
// The simulation thread prepares a small bank of fractional-delay filters.
// Downsampling narrows the passband before discarding samples. No per-rate
// copies of the clip, allocations or trigonometry in the audio callback.
struct Sound::Resampler {
    static constexpr int half=12, phases=64;
    float kernel[phases+1][2*half];
    double position{}, speed;
    explicit Resampler(double multiplier) : speed(multiplier) {
        constexpr double pi=std::numbers::pi;
        const double cutoff=std::min(1.,1./speed);
        for (int phase=0;phase<=phases;++phase) {
            double sum=0;
            for (int k=0;k<2*half;++k) {
                const double x=pi*(k-half+1-double(phase)/phases);
                const double sinc=x==0 ? cutoff : std::sin(cutoff*x)/x;
                const double weight=sinc*(.5+.5*std::cos(x/half));
                kernel[phase][k]=float(weight);
                sum+=weight;
            }
            for (float& weight:kernel[phase]) weight/=float(sum);
        }
    }
    void mix(Voice& voice,float* out,size_t frames) {
        if (!voice.clip) return;
        const auto* pcm=voice.clip->pcm.get();
        const auto length=ptrdiff_t(voice.clip->samples/2);
        for (size_t i=0;i<frames;++i) {
            const auto current=ptrdiff_t(position);
            const auto first=current-half+1;
            const auto& weights=kernel[int((position-current)*phases+.5)];
            float l=0, r=0;
            // Zero outside the clip. Do not read the next voice at either edge.
            const auto end=std::min<ptrdiff_t>(2*half,length-first);
            for (auto k=std::max<ptrdiff_t>(0,-first); k<end; ++k) {
                const auto frame=2*(first+k);
                l+=weights[k]*pcm[frame];
                r+=weights[k]*pcm[frame+1];
            }
            out[i*2]+=l*voice.left;
            out[i*2+1]+=r*voice.right;
            position+=speed;
            if (position>=length) { voice.clip=nullptr; break; }
        }
    }
};
#endif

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
#ifdef __EMSCRIPTEN__
    audioPrepare();
#else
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
    const auto startSong=[&](const Voice& v) {
        if (!v.clip) return;
        const auto& clip=*v.clip;
        audioStart(id,clip.pcm.get(),int(clip.samples/2),rate,v.outgoing?0:v.left,0,
                   v.outgoing?2:1,v.loop,float(v.duration-v.elapsed)/rate,1,
                   double(v.cursor/2)/rate,v.left*v.envelope());
    };
#ifndef IFSCAPE_RELEASE
    if (silentMonitor_) {
        for (const auto& tail:tails_) startSong(tail);
        for (size_t i=0;i<effects_.size();++i) {
            const auto& v=effects_[(next_+i)%effects_.size()];
            if (!v.clip) continue;
            const float gain=std::max(v.left,v.right);
            const float pan=gain?(v.right-v.left)/gain:0;
            audioStart(id,v.clip->pcm.get(),int(v.clip->samples/2),rate,gain,pan,0,0,0,
                       v.speed,v.sourceFrame()/rate,0);
        }
    }
#endif
    startSong(music_);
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
void Sound::play(const std::string& file,float gain,float pan,float speed) {
    if (!(speed>=.25f && speed<=4.f))
        throw std::invalid_argument("sound playback rate must be in [0.25,4]");
    preload(file); ++requests_;
    const auto& clip = clips_.at(file);
    gain = clamp(gain); pan = std::clamp(pan,-1.f,1.f);
#ifndef IFSCAPE_RELEASE
    if (trace) {
        Json cue={{"kind","play"},{"file",file},{"gain",gain},{"pan",pan}};
        if (speed!=1) cue["rate"]=speed;
        trace->push(std::move(cue));
    }
#endif
#ifdef __EMSCRIPTEN__
    if (output_) audioStart(output_->id,clip.pcm.get(),int(clip.samples/2),rate,gain,pan,0,0,0,speed,0,0);
#else
    auto sampler=speed!=1 ? std::make_unique<Resampler>(speed) : nullptr;
#endif
    const std::lock_guard guard(lock_);
    const auto index=next_++ % effects_.size();
#ifndef __EMSCRIPTEN__
    // The displaced filter is destroyed on this thread after releasing the lock.
    sampler.swap(resamplers_[index]);
#endif
    effects_[index] = {&clip,0,gain*clamp(1-pan),gain*clamp(1+pan),false};
#ifndef IFSCAPE_RELEASE
    effects_[index].speed=speed;
#endif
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
        audioStart(output_->id,clip.pcm.get(),int(clip.samples/2),rate,gain,0,1,loop,float(frames)/rate,1,0,0);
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
#ifndef IFSCAPE_RELEASE
void Sound::skipReplayTick() {
    if (output_) throw std::logic_error("cannot skip a running audio device");
    constexpr uint32_t frames=rate/60;
    static_assert(rate%60==0);
    const auto skip=[](Voice& v) {
        if (!v.clip) return;
        // The cursor counts interleaved output samples. sourceFrame maps it
        // to the pitched clip without rounding each step independently.
        v.cursor+=2*frames;
        if (v.loop) v.cursor%=v.clip->samples;
        else if (v.sourceFrame()>=double(v.clip->samples/2)) { v.clip=nullptr; return; }
        if (v.duration && (v.elapsed+=frames)>=v.duration) {
            if (v.outgoing) v.clip=nullptr;
            v.duration=v.elapsed=0;
        }
    };
    skip(music_);
    for (auto& tail:tails_) skip(tail);
    for (size_t i=0;i<effects_.size();++i) {
        skip(effects_[i]);
#ifndef __EMSCRIPTEN__
        if (effects_[i].clip && resamplers_[i])
            resamplers_[i]->position=effects_[i].sourceFrame();
#endif
    }
}
Json Sound::replayVoices() const {
    if (output_) throw std::logic_error("inspect replay voices before device activation");
    auto voices=Json::array();
    const auto add=[&](const Voice& v,const char* kind) {
        if (!v.clip) return;
        for (const auto& [file,clip]:clips_) if (&clip==v.clip) {
            const float gain=std::max(v.left,v.right);
            voices.push_back({{"kind",kind},{"file",file},{"sourceFrame",v.sourceFrame()},
                              {"rate",v.speed},{"loop",v.loop},{"gain",gain*v.envelope()},
                              {"pan",gain?(v.right-v.left)/gain:0},{"rampFrames",v.duration-v.elapsed}});
            break;
        }
    };
    add(music_,"music");
    for (const auto& tail:tails_) add(tail,"tail");
    for (size_t i=0;i<effects_.size();++i) add(effects_[(next_+i)%effects_.size()],"play");
    return voices;
}
#endif
Sound::Levels Sound::mix(float* out,size_t frames) {
    Levels levels;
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
                v.duration=v.elapsed=0;
            }
            if (v.cursor==v.clip->samples) {
                if (!v.loop) { v.clip=nullptr; return; }
                v.cursor=0;
            }
        }
    };
    append(music_);
    for (auto& tail:tails_) append(tail);
    for (size_t i=0;i<effects_.size();++i) {
#ifndef __EMSCRIPTEN__
        if (resamplers_[i]) {
            resamplers_[i]->mix(effects_[i],out,frames);
            continue;
        }
#endif
        append(effects_[i]);
    }
    for (size_t i=0;i<frames*2;++i) {
        const float raw=out[i]*master_;
#if !defined(IFSCAPE_RELEASE) && !defined(__EMSCRIPTEN__)
        levels.peaks[i&1]=std::max(levels.peaks[i&1],std::abs(raw));
        levels.clippedSamples+=std::abs(raw)>1.f;
#endif
        const float sample=std::clamp(raw,-1.f,1.f);
        peak_=std::max(peak_,std::abs(sample));
        out[i]=silentMonitor_?0.f:sample;
    }
    mixedFrames_+=frames;
#if !defined(IFSCAPE_RELEASE) && !defined(__EMSCRIPTEN__)
    for (size_t n=0;n<2;++n) channelPeaks_[n]=std::max(channelPeaks_[n],levels.peaks[n]);
    clippedSamples_+=levels.clippedSamples;
#endif
    return levels;
}
#if defined(__EMSCRIPTEN__) && !defined(IFSCAPE_RELEASE)
void Sound::sampleMonitor() {
    if (output_ && silentMonitor_) peak_=std::max(peak_,audioMeter(output_->id,channelPeaks_.data()));
}
#endif
Json Sound::stats() const {
    const std::lock_guard guard(lock_);
    Json status={{"activated",bool(output_)},{"decodedBytes",decodedBytes_},{"clips",clips_.size()},
            {"requests",requests_},{"music",song_},{"volume",master_},{"loop",music_.loop}};
#ifndef __EMSCRIPTEN__
    status["mixedFrames"]=mixedFrames_;
    status["signalPeak"]=peak_;
#ifndef IFSCAPE_RELEASE
    status["channelPeaks"]=channelPeaks_;
    status["clippedSamples"]=clippedSamples_;
#endif
    status["monitorMuted"]=silentMonitor_;
#elif !defined(IFSCAPE_RELEASE)
    if (silentMonitor_) {
        status["sampledPeak"]=peak_;
        status["sampledChannelPeaks"]=channelPeaks_;
        status["monitorMuted"]=true;
    }
#endif
    return status;
}
} // namespace ifscape
