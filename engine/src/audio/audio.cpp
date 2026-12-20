#include "audio.hpp"
#include "miniaudio_config.h"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <numbers>
#include <stdexcept>
#include <utility>
#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#endif

namespace ifscape {
namespace {
float clamp(float x) { return std::clamp(x,0.f,1.f); }
uint32_t fadeFrames(float seconds) {
    if (!(seconds>=0 && seconds<=60)) throw std::invalid_argument("audio ramp must be 0..60 seconds");
    return uint32_t(std::round(double(seconds)*Sound::rate));
}
#ifdef __EMSCRIPTEN__
// Web Audio schedules whole clips independently of browser rendering cadence.
// Clip keys are stable map node addresses until this Sound instance is destroyed.
EM_JS(void, audioPrepare, (), {
    if (typeof AudioContext==='undefined') return;
    try {
        // Some browsers synchronously query the output device during construction.
        // No mixer, destination connection or playback until the first gesture.
        if (!Module.audioContext) {
            const ctx=new AudioContext();
            Module.audioContext=ctx;
            ctx.suspend().catch(()=>{});
        }
        if (Module.primeRoom) {
            const {settings,owner}=Module.primeRoom;
            globalThis.IfscapeAcoustics.prepare(Module.audioContext,settings,owner);
            Module.primeRoom=null;
        }
    } catch (_) { /* A browser may require construction inside the gesture. */ }
});
EM_JS(int, audioOpen, (uintptr_t id, int monitor, int replacing), {
    try {
        if (!Module.audioContext || Module.audioContext.state==='closed') Module.audioContext = new AudioContext();
        const ctx = Module.audioContext;
        if (!replacing) ctx.resume();
        if (!Module.mixers) Module.mixers = new Map();
        if (!Module.mixers.has(id)) {
            const gain = ctx.createGain();
            const mixer = {gain:gain, clips:new Map(), song:null, active:new Set(), music:new Set(),
                           loops:[], tails:[]};
            mixer.bytes=0;
            mixer.idle=0;
            mixer.staging=true;
            // Keep the session envelope independent of user volume automation.
            mixer.gate=ctx.createGain();
            mixer.gate.connect(gain);
            mixer.graph=new globalThis.IfscapeAcoustics(ctx,mixer.gate,monitor);
            // Layered music and loops submitted in one task share one
            // downbeat even when a later file still needs decoding.
            const waiting=new Map();
            mixer.retire=()=>{
                if (mixer.timer) {
                    mixer.timer.onended=null;
                    mixer.timer.disconnect();
                    mixer.timer=null;
                }
                if (mixer.previous) {
                    mixer.previous.close();
                    mixer.previous=null;
                }
            };
            mixer.flush=(immediate=false)=>{
                if (mixer.closed) return;
                const start=ctx.currentTime+(immediate?0:.003);
                for (const [s,play] of waiting) {
                    s.start(start,play.offset);
                    if (play.tail) s.stop(start+play.tail);
                }
                waiting.clear();
                if (!mixer.previous) return;
                const enter=mixer.gate.gain;
                if (immediate) {
                    // Even two replacements in the same task have at most
                    // one outgoing graph. Promote the committed one now.
                    enter.cancelScheduledValues(start);
                    enter.setValueAtTime(1,start);
                    mixer.retire();
                } else if (!mixer.timer) {
                    const leave=mixer.previous.gate.gain;
                    const end=start+.008;
                    leave.setValueAtTime(1,start);
                    leave.linearRampToValueAtTime(0,end);
                    enter.setValueAtTime(0,start);
                    enter.linearRampToValueAtTime(1,end);
                    const timer=mixer.timer=ctx.createConstantSource();
                    timer.offset.value=0;
                    timer.connect(gain);
                    timer.onended=mixer.retire;
                    timer.start();
                    timer.stop(end);
                }
            };
            mixer.requestStart=()=>{
                if (mixer.queued) return;
                mixer.queued=true;
                queueMicrotask(async()=>{
                    if (mixer.graph.backend==='loading') await mixer.graph.ready;
                    mixer.queued=false;
                    mixer.flush();
                });
            };
            mixer.schedule=(source,offset,tail=0)=>{
                waiting.set(source,{offset,tail});
                if (!mixer.staging) mixer.requestStart();
            };
            mixer.halt=(source,at=0)=>{
                // A replacement can refer to the same buffer in this task.
                // Retain it until attach(), as a real onended event would.
                if (source.canceled) return;
                if (waiting.delete(source)) {
                    source.canceled=true;
                    queueMicrotask(()=>source.onended());
                }
                else source.stop(at);
            };
            mixer.trim=(incoming)=>{
                // Only short effects may remain idle. Evict oldest first.
                for (const [key,c] of mixer.clips) {
                    if (mixer.idle<=4194304 && mixer.bytes+incoming<=201326592) break;
                    if (!c.active) {
                        mixer.bytes-=c.bytes;
                        mixer.idle-=c.bytes;
                        mixer.clips.delete(key);
                    }
                }
            };
            mixer.attach=(source,key)=>{
                const c=mixer.clips.get(key);
                if (!c.active++) mixer.idle-=c.bytes;
                source.buffer=c.buffer;
                source.releaseBuffer=()=>{
                    if (--c.active || mixer.closed) return;
                    mixer.clips.delete(key);
                    if (c.paged) {
                        mixer.bytes-=c.bytes;
                    } else {
                        mixer.idle+=c.bytes;
                        mixer.clips.set(key,c);
                        mixer.trim(0);
                    }
                };
            };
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
            mixer.close=()=>{
                mixer.closed=true;
                mixer.retire();
                for (const source of mixer.active) mixer.halt(source);
                for (const v of [...mixer.loops,...mixer.tails]) if (v) mixer.halt(v.source);
                mixer.graph.close();
                mixer.gate.disconnect();
                gain.disconnect();
                if (mixer.meter) {
                    mixer.meter.disconnect();
                    mixer.split.disconnect();
                    for (const node of mixer.channels) node.disconnect();
                    mixer.mute.disconnect();
                }
                mixer.clips.clear();
            };
            Module.mixers.set(id, mixer);
        }
        return 1;
    } catch (e) { console.warn("Web Audio",e); return 0; }
});
EM_JS(int, audioHasBuffer, (uintptr_t id, uintptr_t key), {
    return Module.mixers.get(id).clips.has(key);
});
EM_JS(void, audioBeginHandoff, (uintptr_t id), {
    const m=Module.mixers.get(id);
    if (m.previous) m.flush(true);
});
EM_JS(void, audioCommit, (uintptr_t id,uintptr_t previous), {
    const m=Module.mixers.get(id);
    if (previous) {
        const old=Module.mixers.get(previous);
        Module.mixers.delete(previous);
        if (m.meter) old.close();
        else {
            // A source can round to the sample just before its envelope.
            m.gate.gain.value=0;
            m.previous=old;
        }
    }
    m.staging=false;
    m.requestStart();
});
EM_JS(int, audioPrepareBuffer, (uintptr_t key, int frames, int rate), {
    if (!Module.audioPrepared) Module.audioPrepared=new Map();
    try {
        // A buffer can exist before the first input gesture. It is not
        // connected to a destination until a real playback request.
        const b=new AudioBuffer({numberOfChannels:2,length:frames,sampleRate:rate});
        Module.audioPrepared.set(key,b);
        return 1;
    } catch (e) { return 0; }
});
EM_JS(void, audioDropPreparation, (uintptr_t key), {
    if (Module.audioPrepared) Module.audioPrepared.delete(key);
});
// Buffer identity is the stable address of a Sound::Clip, including for
// compressed clips whose source pages can move or be replaced.
EM_JS(int, audioReserve, (uintptr_t id, uintptr_t key, int frames, int rate, int paged,
                          uintptr_t previous, uintptr_t shared), {
    const m=Module.mixers.get(id);
    if (m.clips.has(key)) return 0;
    const bytes=frames*8;
    if (!m.staging) m.trim(bytes);
    if (m.bytes+bytes>201326592) return -1;
    try {
        const old=shared && Module.mixers.get(previous).clips.get(shared);
        const warm=shared && Module.audioPrepared && Module.audioPrepared.get(shared);
        const cached=Module.audioPrepared && Module.audioPrepared.get(key);
        const buffer=(old && old.buffer) || warm || cached || Module.audioContext.createBuffer(2,frames,rate);
        if (cached) Module.audioPrepared.delete(key);
        m.clips.set(key,{buffer,bytes,paged,active:0,shared:old?shared:0});
        m.bytes+=bytes;
        m.idle+=bytes;
        return old?2:warm?3:1;
    } catch (e) {
        console.warn("Web Audio buffer",e);
        return -1;
    }
});
EM_JS(void, audioFill, (uintptr_t id, uintptr_t key, const float* pcm, int offset, int frames), {
    const buffer=id?Module.mixers.get(id).clips.get(key).buffer:Module.audioPrepared.get(key);
    for (let channel=0; channel<2; ++channel) {
        const data=buffer.getChannelData(channel);
        let index=(pcm>>>2)+channel;
        for (let i=offset;i<offset+frames;++i,index+=2) data[i]=HEAPF32[index];
    }
});
#ifndef IFSCAPE_RELEASE
EM_JS(int, audioBytes, (uintptr_t id, int idle), {
    const m=Module.mixers.get(id);
    return idle?m.idle:m.bytes;
});
EM_JS(int, audioOutgoing, (uintptr_t id), {
    const m=Module.mixers.get(id);
    if (!m.previous) return -1;
    // Count the union, even if a one-shot has already ended on either side.
    let bytes=m.previous.bytes;
    for (const c of m.clips.values())
        if (c.shared && m.previous.clips.has(c.shared)) bytes-=c.bytes;
    return bytes;
});
#endif
EM_JS(void, audioClose, (uintptr_t id), {
    Module.mixers.get(id).close();
    Module.mixers.delete(id);
});
#ifndef IFSCAPE_RELEASE
EM_JS(float, audioMeter, (uintptr_t id, float* channels), {
    const m = Module.mixers.get(id);
    m.graph.sample();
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
EM_JS(float, audioBusPeak, (uintptr_t id,int index), {
    return Module.mixers.get(id).graph.peaks[index];
});
EM_JS(int, audioRoomMode, (uintptr_t id), {
    return ['off','loading','worklet','convolution'].indexOf(Module.mixers.get(id).graph.backend);
});
#endif
EM_JS(void, audioVolume, (uintptr_t id, float volume), {
    Module.mixers.get(id).gain.gain.value = volume;
});
EM_JS(void, audioBus, (uintptr_t id, int bus, float gain, float fade, float initial), {
    Module.mixers.get(id).graph.bus(bus,gain,fade,initial);
});
EM_JS(void, audioRoom, (uintptr_t id, float gain, float decay, float hfRatio, float preDelay,
                        float fade, float initial), {
    const settings={gain,decay,hfRatio,preDelay,fade};
    const mixer=Module.mixers && Module.mixers.get(id);
    if (mixer) mixer.graph.room(settings,initial);
    else if (Module.audioContext) globalThis.IfscapeAcoustics.prepare(Module.audioContext,settings,id);
    else Module.primeRoom={settings,owner:id};
});
EM_JS(void, audioForgetRoom, (uintptr_t id), {
    if (Module.primeRoom && Module.primeRoom.owner===id) Module.primeRoom=null;
    globalThis.IfscapeAcoustics.forget(Module.audioContext,id);
});
// A slot owns at most one playing source and one outgoing tail. Retarget
// its automation without new AudioBufferSourceNodes or a playback seek.
EM_JS(void, audioLoop, (uintptr_t id, int slot, uintptr_t key,
                        float left, float right, float speed, float fade, double offset,
                        float startL, float startR, float startRate, int tail,
                        int bus, float send, float occlusion, float startSend, float startOcclusion,
                        float dry, float startDry), {
    const m=Module.mixers.get(id), ctx=Module.audioContext;
    const now=ctx.currentTime;
    const ramp=(p,value)=>{
        const current=p.value;
        p.cancelScheduledValues(now);
        p.setValueAtTime(fade?current:value,now);
        if (fade) p.linearRampToValueAtTime(value,now+fade);
    };
    let v=tail?null:m.loops[slot], initial=null;
    const old=m.tails[slot];
    if (!tail && (!key || !v || v.key!==key)) {
        if (old && (!fade || v)) { m.halt(old.source); m.tails[slot]=null; }
        if (v) {
            if (fade) {
                ramp(v.l.gain,0); ramp(v.r.gain,0);
                ramp(v.source.playbackRate,v.source.playbackRate.value);
                // Freeze the environmental mix just like retireLoop(). A
                // disappearing source must not drift to a new obstruction.
                for (const g of [v.route.direct,v.route.low,v.route.send,v.route.trim])
                    if (g) ramp(g.gain,g.gain.value);
                m.tails[slot]=v;
            }
            m.halt(v.source,now+fade);
            m.loops[slot]=null;
            v=null;
        }
        if (!key) return;
    }
    if (!v) {
        const source=ctx.createBufferSource();
        m.attach(source,key);
        source.loop=true;
        source.playbackRate.value=startRate;
        const split=ctx.createChannelSplitter(2), merge=ctx.createChannelMerger(2);
        const l=ctx.createGain(), r=ctx.createGain();
        l.gain.value=startL; r.gain.value=startR;
        source.connect(split);
        split.connect(l,0); split.connect(r,1);
        l.connect(merge,0,0); r.connect(merge,0,1);
        const route=m.graph.route(merge,bus,startSend,startOcclusion,startDry);
        initial={send:startSend,occlusion:startOcclusion,dry:startDry};
        const voice={source,key,l,r,route};
        (tail?m.tails:m.loops)[slot]=v=voice;
        source.onended=()=>{
            source.releaseBuffer();
            if (m.loops[slot]===voice) m.loops[slot]=null;
            if (m.tails[slot]===voice) m.tails[slot]=null;
            route.close();
            for (const node of [source,split,l,r]) node.disconnect();
        };
        m.schedule(source,offset,tail?fade:0);
    }
    v.route.update(bus,send,occlusion,fade,dry,initial);
    ramp(v.l.gain,left); ramp(v.r.gain,right); ramp(v.source.playbackRate,speed);
});
EM_JS(void, audioStopMusic, (uintptr_t id, float fade), {
    const m = Module.mixers.get(id);
    if (!fade) {
        for (const s of m.music) { m.halt(s); m.active.delete(s); }
        m.music.clear();
    } else if (m.song) {
        const now = Module.audioContext.currentTime;
        const g = m.song.ifscapeGain;
        const current = g.value;
        g.cancelScheduledValues(now);
        g.setValueAtTime(current,now);
        g.linearRampToValueAtTime(0,now+fade);
        m.halt(m.song,now+fade);
        if (m.music.size>2) {
            const oldest = m.music.values().next().value;
            m.halt(oldest);
            m.music.delete(oldest);
            m.active.delete(oldest);
        }
    }
    m.song = null;
});
EM_JS(void, audioStart, (uintptr_t id, uintptr_t key,
                        float gain, float pan, int song, int loop, float fade, float speed,
                        double offset, float initial, int bus, float send, float occlusion, float dry), {
    const m = Module.mixers.get(id);
    const ctx = Module.audioContext;
    const source = ctx.createBufferSource();
    const volume = ctx.createGain();
    // A second transition can arrive before Web Audio renders a quantum.
    // Its outgoing level must not jump to the destination of this ramp.
    volume.gain.value = fade ? initial : gain;
    m.attach(source,key);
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
        for (const s of m.active) { if (!m.music.has(s)) { m.halt(s); m.active.delete(s); break; } }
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
        balance=[split,trim,merge];
    }
    const route=m.graph.route(balance?balance[2]:volume,bus,send,occlusion,dry);
    source.onended = () => {
        route.close();
        source.releaseBuffer();
        m.active.delete(source); m.music.delete(source);
        if (m.song===source) m.song=null;
        source.disconnect(); volume.disconnect();
        if (balance) for (const node of balance) node.disconnect();
    };
    if (song || m.staging || (m.previous && !m.timer) || (send && m.graph.backend==='loading'))
        m.schedule(source,offset,song===2?fade:0);
    else source.start(0,offset);
});
#endif
} // namespace

#ifndef __EMSCRIPTEN__
// The simulation thread prepares a small bank of fractional-delay filters.
// Downsampling narrows the passband before discarding samples. No per-rate
// copies of the clip, allocations or trigonometry in the audio callback.
struct Sound::Resampler {
    static constexpr int half = Reader::filterHalf, phases = 64;
    float kernel[phases+1][2*half];
    double position{}, speed;
    explicit Resampler(double multiplier,double ratio=1) : speed(multiplier) {
        constexpr double pi=std::numbers::pi;
        const double cutoff=std::min(1.,1./(speed*ratio));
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
    static constexpr unsigned stepsPerUnit=8;
    static std::span<const Resampler> loopFilters();
    void mix(Voice& voice,float* out,size_t frames) {
        if (!voice.clip) return;
        Reader reader(*voice.clip);
        const double length=double(voice.clip->samples/2);
        for (size_t i=0;i<frames;++i) {
            const double source=position*voice.clip->ratio;
            const auto* weights=kernel[int((source-std::floor(source))*phases+.5)];
            const auto sample=reader.sample(position,speed,false,weights);
            out[2*i]+=sample.x*voice.left;
            out[2*i+1]+=sample.y*voice.right;
            position+=speed;
            voice.cursor+=2;
            if (position>=length) { voice.clip=nullptr; break; }
        }
    }
};
std::span<const Sound::Resampler> Sound::Resampler::loopFilters() {
    // Share the bank between voices, sessions and callbacks. Adjacent
    // low-pass filters crossfade as a looping emitter changes its speed.
    static const auto filters=[]<size_t... I>(std::index_sequence<I...>) {
        return std::array{Resampler(1.+double(I)/stepsPerUnit)...};
    }(std::make_index_sequence<3*stepsPerUnit+1>{});
    return filters;
}
#endif

// Keep replay, ramps, fades and device cursors on the 48 kHz clock. Read
// the original signal at its own rate so a pitched stream is filtered once.
Vec2 Sound::Reader::sample(double position,double speed,bool wrap,const float* filter) {
    const auto source=position*clip.ratio;
    const auto length=ptrdiff_t(clip.frames);
    const auto index=std::min(length-1,ptrdiff_t(source));
#ifndef __EMSCRIPTEN__
    speed*=clip.ratio;
    if (filter || speed>1 || source!=index) {
        const float* high=filter;
        float amount=0;
        if (!filter) {
            const auto bank=Resampler::loopFilters();
            const auto phase=int((source-index)*Resampler::phases+.5);
            const auto row=std::max(0.,speed-1.)*Resampler::stepsPerUnit;
            const auto a=std::min(size_t(row),bank.size()-2);
            filter=bank[a].kernel[phase];
            high=bank[a+1].kernel[phase];
            amount=float(row-a);
        }
        Vec2 result(0);
        auto seek=index-Resampler::half+1;
        if (wrap) while (seek<0) seek+=length;
        if (seek>=0) {
            const auto* start=at(size_t(seek));
            if (size_t(seek)+2*Resampler::half<=page.first+page.count) {
                for (int k=0;k<2*Resampler::half;++k) {
                    const auto weight=filter[k]+amount*(high[k]-filter[k]);
                    result.x+=weight*start[2*k];
                    result.y+=weight*start[2*k+1];
                }
                return result;
            }
        }
        for (int k=0;k<2*Resampler::half;++k) {
            if (seek>=0 && seek<length) {
                const float weight=filter[k]+amount*(high[k]-filter[k]);
                const auto* frame=at(size_t(seek));
                result.x+=weight*frame[0];
                result.y+=weight*frame[1];
            }
            if (++seek==length && wrap) seek=0;
        }
        return result;
    }
#endif
    const auto* frame=at(size_t(index));
    return {frame[0],frame[1]};
}

struct Sound::Device {
#ifdef __EMSCRIPTEN__
    uintptr_t id{};
    ~Device() { if (id) audioClose(id); }
#else
    ma_device device{};
    bool ready = false;
    Sound* target{};
    std::mutex binding;
#ifndef IFSCAPE_RELEASE
    // Time real requests, including any wait for a scene or mixer lock.
    // Offline mixing stays deterministic. No sorting or allocation here.
    struct Budget {
        using Clock = std::chrono::steady_clock;
        std::array<float, 256> recent{};
        uint64_t calls{}, late{};
        uint32_t minFrames{}, maxFrames{}, peakFrames{};
        double peakMs{}, sumMs{}, peakRatio{};
        void add(Clock::time_point start, uint32_t frames) {
            if (!frames)
                return;
            const double ms = std::chrono::duration<double, std::milli>(Clock::now() - start).count();
            const double ratio = ms * Sound::rate / (1000. * frames);
            minFrames = calls ? std::min(frames, minFrames) : frames;
            maxFrames = std::max(frames, maxFrames);
            recent[calls++ % recent.size()] = float(ms);
            sumMs += ms;
            late += ratio > 1;
            if (ratio > peakRatio) {
                peakRatio = ratio;
                peakMs = ms;
                peakFrames = frames;
            }
        }
        Json describe() {
            const auto count = std::min(size_t(calls), recent.size());
            std::sort(recent.begin(), recent.begin() + count);
            return {{"calls", calls},
                    {"overBudget", late},
                    {"minFrames", minFrames},
                    {"maxFrames", maxFrames},
                    {"meanMs", calls ? sumMs / calls : 0},
                    {"window", count},
                    {"p95Ms", count ? recent[(count * 95 + 99) / 100 - 1] : 0},
                    {"worst", {{"fraction", peakRatio}, {"ms", peakMs}, {"frames", peakFrames}}}};
        }
    } budget;
#endif
    static void callback(ma_device* device,void* out,const void*,ma_uint32 frames) {
#ifndef IFSCAPE_RELEASE
        const auto started = Budget::Clock::now();
#endif
        auto& self=*static_cast<Device*>(device->pUserData);
        const std::lock_guard guard(self.binding);
        auto* stereo=static_cast<float*>(out);
        if (self.target) {
            self.target->mix(stereo, frames);
#ifndef IFSCAPE_RELEASE
            self.budget.add(started, frames);
#endif
        } else
            std::fill_n(stereo, size_t(frames) * 2, 0.f);
    }
    ~Device() { if (ready) ma_device_uninit(&device); }
#endif
};
Sound::Sound(Assets& assets,const Sound* reuse) : assets_(assets) {
    if (reuse) for (const auto& [name,clip]:reuse->clips_) {
        // The previous device may still be using its decoder during reload.
        if (clip.pages) preload(name);
        else {
            clips_.emplace(name,clip);
            decodedBytes_+=clip.decoded;
        }
    }
}
Sound::~Sound() {
    // The native callback must join before voices or their samples disappear.
    output_.reset();
#ifdef __EMSCRIPTEN__
    if (mixer_.active()) audioForgetRoom(reinterpret_cast<uintptr_t>(this));
    for (const auto& item:pending_) audioDropPreparation(reinterpret_cast<uintptr_t>(item.clip));
#endif
}
void Sound::prepare(const std::string& file) {
    preload(file);
    ++preparations_;
#ifndef IFSCAPE_RELEASE
    if (trace) trace->push({{"kind","prepare"},{"file",file}});
#endif
#ifdef __EMSCRIPTEN__
    const auto* clip=&clips_.at(file);
    constexpr size_t limit=32*1024*1024;
    const auto size=clip->frames*8;
    if (!clip->pages || size>limit ||
        (output_ && audioHasBuffer(output_->id,reinterpret_cast<uintptr_t>(clip)))) return;
    for (const auto& item:pending_) if (item.clip==clip) return;
    while (pendingBytes_+size>limit) {
        const auto* old=pending_.front().clip;
        audioDropPreparation(reinterpret_cast<uintptr_t>(old));
        pendingBytes_-=old->frames*8;
        pending_.erase(pending_.begin());
    }
    pending_.push_back({clip});
    pendingBytes_+=size;
#endif
}
#ifdef __EMSCRIPTEN__
void Sound::pumpPreparation() {
    // Warm incrementally on real display frames, never on replay ticks.
    // Pending buffers cannot play or change the deterministic voice clocks.
    const auto deadline=emscripten_get_now()+1;
    unsigned pages=0;
    for (auto it=pending_.begin();it!=pending_.end();) {
        const auto& clip=*it->clip;
        const auto key=reinterpret_cast<uintptr_t>(&clip);
        if (!it->written && !audioPrepareBuffer(key,int(clip.frames),int(clip.frequency))) {
            pendingBytes_-=clip.frames*8;
            it=pending_.erase(it);
            continue;
        }
        while (it->written<clip.frames) {
            const auto block=clip.block(it->written);
            audioFill(0,key,block.pcm,int(it->written),int(block.count));
            it->written+=block.count;
            if (++pages==12 || emscripten_get_now()>=deadline) return;
        }
        ++it;
    }
}
void Sound::prepareBuffer(const Clip& clip,uintptr_t previous,uintptr_t shared) {
    const auto key=reinterpret_cast<uintptr_t>(&clip);
    const auto id=output_->id;
    const int state=audioReserve(id,key,int(clip.frames),int(clip.frequency),clip.pages!=nullptr,previous,shared);
    if (state<0) throw std::runtime_error("Web Audio buffer allocation failed or exceeded 192 MiB");
    if (!state) return;
    size_t first=0;
    for (auto it=pending_.begin();it!=pending_.end();++it) if (it->clip==&clip) {
        first=it->written;
        pendingBytes_-=clip.frames*8;
        pending_.erase(it);
        break;
    }
    if (state>1) {
#ifndef IFSCAPE_RELEASE
        ++handoff_.borrowed;
        (state==2 ? handoff_.sharedBytes : handoff_.warmBytes)+=clip.frames*8;
#endif
        return;
    }
    while (first<clip.frames) {
        const auto block=clip.block(first);
        audioFill(id,key,block.pcm,int(first),int(block.count));
        first+=block.count;
    }
}
#endif
void Sound::transferDevice(Sound& previous) {
#ifndef __EMSCRIPTEN__
    if (!previous.output_) return;
    auto& device=*previous.output_;
    const std::lock_guard guard(device.binding);
    silentMonitor_=previous.silentMonitor_;
    device.target=this;
    output_=std::move(previous.output_);
#else
    if (!output_ || !previous.output_) return;
    audioCommit(output_->id,previous.output_->id);
    // The JS graph now owns the bounded outgoing tail. No callback or
    // pointer into the retiring Sound or its Assets is required.
    previous.output_->id=0;
    previous.output_.reset();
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
#ifdef __EMSCRIPTEN__
void Sound::stageHandoff(Sound& previous,bool entering) {
    if (!previous.output_) return;
#ifndef IFSCAPE_RELEASE
    const double begin=emscripten_get_now();
#endif
    try {
        if (!openWeb(previous.silentMonitor_,{},&previous,entering))
            throw std::runtime_error("cannot prepare Web Audio graph");
#ifndef IFSCAPE_RELEASE
        handoff_.stageMs=emscripten_get_now()-begin;
#endif
    } catch (const std::exception& e) {
#ifndef IFSCAPE_RELEASE
        ++previous.handoff_.retained;
        previous.handoff_.rejected=handoff_.needed;
#endif
        throw HandoffFailure(e.what());
    }
}
bool Sound::openWeb(bool silentMonitor,Output prepared,Sound* previous,bool entering) try {
    if (output_) return true;
    // Browser input may be delayed indefinitely. Only an already unlocked
    // scene entry or a paced replay can have meaningful pending one-shots.
    std::map<const Clip*,uintptr_t> plan;
    const auto add=[&](const auto& v){ if (v.clip) plan.emplace(v.clip,0); };
    if (silentMonitor) {
        for (const auto& v:tails_) add(v);
        for (const auto& v:loopTails_) add(v);
    }
    if (silentMonitor || entering) for (const auto& v:effects_) add(v);
    add(music_);
    for (const auto& v:loops_) add(v);
    uint64_t needed=0;
    for (const auto& item:plan) needed+=uint64_t(item.first->frames)*8;
#ifndef IFSCAPE_RELEASE
    handoff_.needed=needed;
#endif
    if (needed>192*1024*1024)
        throw std::runtime_error("Web Audio needs "+std::to_string(needed)+" bytes, exceeding 192 MiB");
    const uintptr_t old=previous ? previous->output_->id : 0;
    if (previous) {
        audioBeginHandoff(old);
#ifndef IFSCAPE_RELEASE
        handoff_.oldBytes=audioBytes(old,0);
        for (const auto& p:previous->pending_) if (p.written) handoff_.oldWarmBytes+=p.clip->frames*8;
#endif
        for (const auto& [file,clip]:clips_) {
            const auto entry=plan.find(&clip);
            if (entry==plan.end()) continue;
            const auto found=previous->clips_.find(file);
            if (found==previous->clips_.end()) continue;
            const auto* candidate=&found->second;
            const auto key=reinterpret_cast<uintptr_t>(candidate);
            if (!audioHasBuffer(old,key) &&
                std::none_of(previous->pending_.begin(),previous->pending_.end(),[&](const Pending& p){
                    return p.clip==candidate && p.written==candidate->frames;
                })) continue;
            if (clip.equivalent(*candidate)) entry->second=key;
        }
    }
    const auto id = reinterpret_cast<uintptr_t>(this);
    auto output=prepared?std::move(prepared):Output(new Device);
    if (!audioOpen(id,silentMonitor,previous!=nullptr)) return false;
    silentMonitor_=silentMonitor;
    output_=std::move(output);
    output_->id = id;
    // Finish every decode before starting any envelopes or transient voices.
    for (const auto& [clip,shared]:plan) prepareBuffer(*clip,old,shared);
    audioVolume(id,master_);
    if (mixer_.active()) {
        for (int i=0;i<4;++i) {
            const auto& fader=mixer_.bus(i);
            if (fader.target!=1 || fader.left()) audioBus(id,i,fader.target,float(fader.left())/rate,fader.value());
        }
        const auto& room=mixer_.room;
        if (room.gain) audioRoom(id,room.gain,room.decay,room.hfRatio,room.preDelay,
                                 float(mixer_.wet.left())/rate,mixer_.wet.value());
    }
    const auto startSong=[&](const Voice& v) {
        if (!v.clip) return;
        const auto& clip=*v.clip;
        audioStart(id,reinterpret_cast<uintptr_t>(&clip),v.outgoing?0:v.left,0,
                   v.outgoing?2:1,v.loop,float(v.duration-v.elapsed)/rate,1,
                   double(v.cursor/2)/rate,v.left*v.envelope(),int(v.route.bus),
                   v.route.send.target,v.route.occlusion.target,v.route.dry.target);
    };
    if (silentMonitor_) for (const auto& tail:tails_) startSong(tail);
    if (silentMonitor_ || entering) {
        for (size_t i=0;i<effects_.size();++i) {
            const auto& v=effects_[(next_+i)%effects_.size()];
            if (!v.clip) continue;
            const float gain=std::max(v.left,v.right);
            const float pan=gain?(v.right-v.left)/gain:0;
            audioStart(id,reinterpret_cast<uintptr_t>(v.clip),gain,pan,0,0,0,
                       v.speed,v.sourceFrame()/rate,0,int(v.route.bus),v.route.send.target,v.route.occlusion.target,
                       v.route.dry.target);
        }
    }
    startSong(music_);
    const auto resumeLoop=[&](const LoopVoice& v,unsigned slot,bool tail) {
        if (!v.clip) return;
        const auto begin=v.current(), target=v.target;
        audioLoop(id,slot,reinterpret_cast<uintptr_t>(v.clip),target.x,target.y,target.z,
                  float(v.duration-v.elapsed)/rate,v.position/rate,begin.x,begin.y,begin.z,tail,
                  int(v.route.bus),v.route.send.target,v.route.occlusion.target,
                  v.route.send.value(),v.route.occlusion.value(),v.route.dry.target,v.route.dry.value());
    };
    for (unsigned slot=0;slot<allSlots;++slot) {
        resumeLoop(loops_[slot],slot,false);
        if (silentMonitor_) resumeLoop(loopTails_[slot],slot,true);
    }
    if (!previous) audioCommit(id,0);
    return true;
} catch (...) {
    // No staged source can start before audioCommit(), even on a partial
    // allocation. Leave the previous graph and all of its buffers intact.
    output_.reset();
    throw;
}
#endif
bool Sound::activate(bool silentMonitor,Output prepared) {
#ifdef __EMSCRIPTEN__
    return openWeb(silentMonitor,std::move(prepared),nullptr,false);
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
void Sound::bus(AudioBus bus,float gain,float rampSeconds) {
    const auto frames=fadeFrames(rampSeconds);
    const std::lock_guard guard(lock_);
    if (!mixer_.setBus(bus,gain,frames)) return;
#ifndef IFSCAPE_RELEASE
    if (trace) trace->push({{"kind","bus"},{"bus",audio::busName(bus)},{"gain",gain},{"fade",float(frames)/rate}});
#endif
#ifdef __EMSCRIPTEN__
    if (output_) audioBus(output_->id,int(bus),gain,float(frames)/rate,-1);
#endif
}
void Sound::reverb(Reverb room,float rampSeconds) {
    setRoom(room,rampSeconds);
    manualRoom_=true;
}
void Sound::setRoom(Reverb room,float rampSeconds,std::optional<std::string_view> zone) {
    const auto frames=fadeFrames(rampSeconds);
    const std::lock_guard guard(lock_);
    if (!mixer_.setRoom(room,frames)) return;
#ifndef IFSCAPE_RELEASE
    if (trace) {
        Json cue={{"kind","reverb"},{"gain",room.gain},{"decay",room.decay},{"hfRatio",room.hfRatio},
                  {"preDelay",room.preDelay},{"fade",float(frames)/rate}};
        if (zone) cue["acousticZone"]=*zone;
        trace->push(std::move(cue));
    }
#endif
#ifdef __EMSCRIPTEN__
    audioRoom(reinterpret_cast<uintptr_t>(this),room.gain,room.decay,room.hfRatio,room.preDelay,float(frames)/rate,-1);
#endif
}
void Sound::play(const std::string& file,float gain,float pan,float speed,AudioMix mix) {
    audio::validate(mix);
    if (!std::isfinite(gain) || !std::isfinite(pan))
        throw std::invalid_argument("sound gain and pan must be finite");
    if (!(speed>=.25f && speed<=4.f))
        throw std::invalid_argument("sound playback rate must be in [0.25,4]");
    preload(file); ++requests_;
    const auto& clip = clips_.at(file);
    gain = clamp(gain); pan = std::clamp(pan,-1.f,1.f);
#ifndef IFSCAPE_RELEASE
    if (trace) {
        Json cue={{"kind","play"},{"file",file},{"gain",gain},{"pan",pan}};
        audio::annotate(cue,mix);
        if (headphones() && mix.direction) {
            const auto d = *mix.direction;
            cue["direction"] = {d.x, d.y, d.z};
        }
        if (speed!=1) cue["rate"]=speed;
        trace->push(std::move(cue));
    }
#endif
#ifdef __EMSCRIPTEN__
    if (output_) {
        prepareBuffer(clip);
        audioStart(output_->id,reinterpret_cast<uintptr_t>(&clip),gain,pan,0,0,0,speed,0,0,
                   int(mix.bus),mix.send,mix.occlusion,mix.dry);
    }
#else
    const bool binaural = headphones() && mix.direction.has_value();
    if (clip.pages || binaural)
        (void)Resampler::loopFilters();
    auto sampler = speed != 1 && !binaural ? std::make_unique<Resampler>(speed, clip.ratio) : nullptr;
#ifdef _WIN32
    auto ears = binaural ? prepareImpact(clip, speed, *mix.direction) : nullptr;
#endif
#endif
    const std::lock_guard guard(lock_);
    if (mix.bus != AudioBus::Effects || mix.send || mix.occlusion || mix.dry != 1)
        mixer_.enable();
    const auto index=next_++ % effects_.size();
#ifndef __EMSCRIPTEN__
    // The displaced filter is destroyed on this thread after releasing the lock.
    sampler.swap(resamplers_[index]);
#endif
#ifdef _WIN32
    // Destroy any displaced processor on the simulation thread, outside the lock.
    auto old = std::move(effects_[index].ears);
#endif
    effects_[index] = {&clip,0,gain*clamp(1-pan),gain*clamp(1+pan),false};
    effects_[index].route.set(mix);
    effects_[index].speed=speed;
#ifdef _WIN32
    effects_[index].ears = std::move(ears);
    ears = std::move(old);
#endif
}
void Sound::spatial(const std::string& file,Vec3 source,Vec3 listener,float gain,float range) {
    Camera3D camera;
    camera.eye = listener;
    camera.target = listener + Vec3(0, 0, -1);
    spatialFromCamera(file, source, camera, gain, range);
}
audio::Balance audio::cameraBalance(Vec3 source, const Camera3D& listener, float gain, float range) {
    const auto delta=source-listener.eye;
    const auto right=glm::cross(listener.target-listener.eye,listener.up);
    const float width=glm::length(right), distance=glm::length(delta);
    if (!std::isfinite(distance) || !std::isfinite(width) || width<1e-6f ||
        !std::isfinite(gain) || !std::isfinite(range) || range<=0)
        throw std::invalid_argument("spatial sound requires a valid camera, finite values and positive range");
    // Keep panning continuous as an emitter crosses the listener.
    const float nearRadius=std::clamp(.1f*range,1.e-6f,.5f);
    const Vec3 east = right / width, front = glm::normalize(listener.target - listener.eye);
    const auto unit = delta / std::max(distance, nearRadius);
    const Vec3 direction{glm::dot(east, unit), glm::dot(glm::cross(east, front), unit), -glm::dot(front, unit)};
    const float t=clamp(distance/range);
    return {gain * (1 - t * t * (3 - 2 * t)), direction};
}
void Audio::spatialFromCamera(const std::string& file,Vec3 source,const Camera3D& listener,
                              float gain,float range,float speed,AudioMix mix) {
    const auto [level, direction] = audio::cameraBalance(source, listener, gain, range);
    mix.direction = direction;
    play(file, level, direction.x, speed, mix);
}
void Audio::loopFromCamera(unsigned slot,const std::string& file,Vec3 source,const Camera3D& listener,
                           float gain,float range,float speed,float rampSeconds,AudioMix mix) {
    const auto [level, direction] = audio::cameraBalance(source, listener, gain, range);
    mix.direction = direction;
    loop(slot, file, level, direction.x, speed, rampSeconds, mix);
}
Vec3 Sound::LoopVoice::current() const {
    if (elapsed==duration) return target;
    return from+(target-from)*(float(elapsed)/duration);
}
void Sound::LoopVoice::ramp(Vec3 next,uint32_t frames) {
    from=current();
    target=next;
    duration=frames;
    elapsed=0;
}
void Sound::LoopVoice::advance(size_t frames) {
    // The first sample uses the rate before the ramp starts. Sum the
    // arithmetic progression so seeking a replay never has to mix the prefix.
    const auto rising=std::min(frames,size_t(duration-elapsed));
    double delta=double(frames-rising)*target.z;
    if (rising) {
        const double mid=elapsed+(double(rising)-1)*.5;
        delta+=rising*(from.z+(double(target.z)-from.z)*mid/duration);
        elapsed+=uint32_t(rising);
    }
    position=std::fmod(position+delta,double(clip->samples/2));
}
void Sound::LoopVoice::mix(float* out,size_t frames,bool tail) {
    if (!clip) return;
    if (tail) frames=std::min(frames,size_t(duration-elapsed));
    const Vec3 first=current();
    if (out && (first.x || first.y || target.x || target.y)) {
        Reader reader(*clip);
        const auto length=ptrdiff_t(clip->samples/2);
        const auto rising=std::min(frames,size_t(duration-elapsed));
        double source=position;
        for (size_t i=0;i<frames;++i) {
            Vec3 value=target;
            double speed=target.z;
            if (i<rising) {
                const double t=double(elapsed+i)/duration;
                value=from+(target-from)*float(t);
                speed=from.z+(double(target.z)-from.z)*t;
            }
            const auto sample=reader.sample(source,speed,true);
            out[2*i]+=sample.x*value.x;
            out[2*i+1]+=sample.y*value.y;
            source+=speed;
            while (source>=length) source-=length;
        }
    }
    advance(frames);
    if (!out) route.advance(uint32_t(frames));
    if (tail && elapsed==duration) clip=nullptr;
}
void Sound::retireLoop(unsigned slot,uint32_t frames) {
    auto& voice=loops_[slot];
    auto& tail=loopTails_[slot];
    if (!frames) tail={};
    else if (voice.clip) {
        tail=voice;
        tail.route.set(voice.route.current());
        tail.ramp({0,0,voice.current().z},frames);
    }
    voice={};
}
void Sound::loop(unsigned slot,const std::string& file,float gain,float pan,float speed,float rampSeconds,AudioMix mix) {
    if (slot>=maxLoops) throw std::invalid_argument("audio loop slot out of range");
    setLoop(slot,file,gain,pan,speed,rampSeconds,mix,{});
}
void Sound::setLoop(unsigned slot,const std::string& file,float gain,float pan,float speed,float rampSeconds,
                    AudioMix mix,std::string_view emitter) {
    audio::validate(mix);
    if (!std::isfinite(gain) || !std::isfinite(pan) || !(speed>=.25f && speed<=4.f))
        throw std::invalid_argument("audio loop requires finite gain and pan and a rate in [0.25,4]");
    const auto frames=fadeFrames(rampSeconds);
    preload(file);
    const auto* clip=&clips_.at(file);
    gain=clamp(gain); pan=std::clamp(pan,-1.f,1.f);
    const Vec3 target{gain*clamp(1-pan),gain*clamp(1+pan),speed};
    auto& voice=loops_[slot];
    if (voice.clip==clip && voice.target==target && voice.duration==frames && voice.route.target()==mix) return;
#ifdef _WIN32
    const bool binaural = headphones() && mix.direction.has_value();
    auto ears = binaural && (voice.clip != clip || !voice.ears) ? newPointSource() : nullptr;
#endif
#ifdef __EMSCRIPTEN__
    if (output_) prepareBuffer(*clip);
#else
    // Build the filter bank on the game thread, outside the mixer lock.
    (void)Resampler::loopFilters();
#endif
    ++requests_;
#ifndef IFSCAPE_RELEASE
    if (trace) {
        Json cue={{"kind","loop"},{"slot",slot},{"file",file},{"gain",gain},{"pan",pan},
                  {"rate",speed},{"fade",float(frames)/rate}};
        if (!emitter.empty()) cue["emitter3d"]=emitter;
        audio::annotate(cue,mix);
        if (headphones() && mix.direction) {
            const auto d = *mix.direction;
            cue["direction"] = {d.x, d.y, d.z};
        }
        trace->push(std::move(cue));
    }
#endif
#ifdef __EMSCRIPTEN__
    if (output_) {
        audioLoop(output_->id,slot,reinterpret_cast<uintptr_t>(clip),
                  target.x,target.y,target.z,float(frames)/rate,0,0,0,speed,0,
                  int(mix.bus),mix.send,mix.occlusion,mix.send,mix.occlusion,mix.dry,mix.dry);
    }
#endif
    const std::lock_guard guard(lock_);
    if (mix.bus != AudioBus::Effects || mix.send || mix.occlusion || mix.dry != 1)
        mixer_.enable();
    if (voice.clip!=clip) {
        retireLoop(slot,frames);
        voice.clip=clip;
        voice.target.z=speed;
        voice.route.set(mix);
    } else voice.route.set(mix,frames);
#ifdef _WIN32
    if (!mix.direction || ears)
        ears.swap(voice.ears);
#endif
    voice.ramp(target,frames);
}
void Sound::stopLoop(unsigned slot,float fadeSeconds) {
    if (slot>=maxLoops) throw std::invalid_argument("audio loop slot out of range");
    clearLoop(slot,fadeSeconds,{});
}
void Sound::clearLoop(unsigned slot,float fadeSeconds,std::string_view emitter) {
    const auto frames=fadeFrames(fadeSeconds);
#ifndef IFSCAPE_RELEASE
    if (trace) {
        Json cue={{"kind","stopLoop"},{"slot",slot},{"fade",float(frames)/rate}};
        if (!emitter.empty()) cue["emitter3d"]=emitter;
        trace->push(std::move(cue));
    }
#endif
#ifdef __EMSCRIPTEN__
    if (output_) audioLoop(output_->id,slot,0,0,0,1,float(frames)/rate,0,0,0,1,0,0,0,0,0,0,1,1);
#endif
    const std::lock_guard guard(lock_);
    retireLoop(slot,frames);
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
void Sound::music(const std::string& file,float gain,bool loop,float fadeSeconds,AudioMix mix) {
    audio::validate(mix);
    if (!std::isfinite(gain)) throw std::invalid_argument("music gain must be finite");
    const auto frames=fadeFrames(fadeSeconds);
    preload(file); ++requests_;
    const auto& clip = clips_.at(file);
    gain = clamp(gain);
#ifndef IFSCAPE_RELEASE
    if (trace) {
        Json cue={{"kind","music"},{"file",file},{"gain",gain},{"loop",loop}};
        audio::annotate(cue,mix,AudioBus::Music);
        if (frames) cue["fade"]=float(frames)/rate;
        trace->push(std::move(cue));
    }
#endif
#ifdef __EMSCRIPTEN__
    if (output_) {
        prepareBuffer(clip);
        audioStopMusic(output_->id,float(frames)/rate);
        audioStart(output_->id,reinterpret_cast<uintptr_t>(&clip),gain,0,1,loop,float(frames)/rate,1,0,0,
                   int(mix.bus),mix.send,mix.occlusion,mix.dry);
    }
#endif
#ifndef __EMSCRIPTEN__
    if (clip.pages) (void)Resampler::loopFilters();
#endif
    const std::lock_guard guard(lock_);
    if (mix!=AudioMix{AudioBus::Music}) mixer_.enable();
    retireMusic(frames);
    song_ = file;
    music_ = {&clip,0,gain,gain,loop,0,frames};
    music_.route.set(mix);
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
    if (!std::isfinite(value)) throw std::invalid_argument("master gain must be finite");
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
    mixer_.advance(frames);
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
    for (auto& v:loops_) v.mix(nullptr,frames,false);
    for (auto& v:loopTails_) v.mix(nullptr,frames,true);
#ifdef _WIN32
    for (auto& v : loops_)
        skipLoopMode(v, frames);
    for (auto& v : loopTails_)
        skipLoopMode(v, frames);
#endif
    for (size_t i=0;i<effects_.size();++i) {
        skip(effects_[i]);
#ifdef _WIN32
        if (effects_[i].ears)
            seekImpact(effects_[i]);
#endif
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
            audio::annotate(voices.back(),v.route.current(),kind==std::string_view("play") ?
                            AudioBus::Effects : AudioBus::Music);
            break;
        }
    };
    add(music_,"music");
    for (const auto& tail:tails_) add(tail,"tail");
    const auto addLoop=[&](const LoopVoice& voice,unsigned slot,const char* kind) {
        if (!voice.clip) return;
        for (const auto& [name,clip]:clips_) if (&clip==voice.clip) {
            const auto current=voice.current();
            const float gain=std::max(current.x,current.y);
            voices.push_back({{"kind",kind},{"file",name},{"slot",slot},{"sourceFrame",voice.position},
                              {"rate",current.z},{"loop",true},{"gain",gain},
                              {"pan",gain?(current.y-current.x)/gain:0},
                              {"rampFrames",voice.duration-voice.elapsed}});
            audio::annotate(voices.back(),voice.route.current());
            break;
        }
    };
    for (unsigned n=0;n<allSlots;++n) {
        addLoop(loops_[n],n,"loop"); addLoop(loopTails_[n],n,"loopTail");
    }
    for (size_t i=0;i<effects_.size();++i) add(effects_[(next_+i)%effects_.size()],"play");
    return voices;
}
#endif
Sound::Levels Sound::mix(float* out,size_t frames) {
    Levels levels;
    std::fill(out,out+frames*2,0.f);
    const std::lock_guard guard(lock_);
    auto render=[](Voice& v,float* out,size_t frames) {
        if (!v.clip) return;
        Reader reader(*v.clip);
        const auto* samples=v.clip->pcm.get();
        for (size_t i=0;i<frames*2;i+=2) {
            const float level=v.envelope();
            if (samples) {
                out[i]+=samples[v.cursor]*v.left*level;
                out[i+1]+=samples[v.cursor+1]*v.right*level;
            } else {
                const auto sample=reader.sample(double(v.cursor/2),1,v.loop);
                out[i]+=sample.x*v.left*level;
                out[i+1]+=sample.y*v.right*level;
            }
            v.cursor+=2;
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
    for (size_t base=0;base<frames;) {
        const size_t n=mixer_.begin(frames-base);
        float* dest=out+base*2;
        const auto append=[&](Voice& v) {
            if (v.clip) mixer_.append(v.route,dest,n,[&](float* p){ render(v,p,n); return !v.clip; });
        };
        append(music_);
        for (auto& tail:tails_) append(tail);
        const auto loop = [&](LoopVoice& v, bool tail) {
            if (!v.clip)
                return;
#ifdef _WIN32
            if (v.ears) {
                mixer_.append(v.route, dest, n,
                              [&](float* p, float* source) { return pointSource(v, p, source, n, tail); });
                return;
            }
#endif
            mixer_.append(v.route, dest, n, [&](float* p) {
                v.mix(p, n, tail);
                return !v.clip;
            });
        };
        for (auto& v:loops_) loop(v,false);
        for (auto& v:loopTails_) loop(v,true);
        for (size_t i=0;i<effects_.size();++i) {
            auto& effect=effects_[i];
            if (!effect.clip) continue;
#ifdef _WIN32
            if (effect.ears) {
                mixer_.append(effect.route, dest, n,
                              [&](float* p, float* source) { return pointSource(effect, p, source, n); });
                continue;
            }
#endif
#ifndef __EMSCRIPTEN__
            if (resamplers_[i]) {
                mixer_.append(effect.route,dest,n,[&](float* p){
                    resamplers_[i]->mix(effect,p,n);
                    return !effect.clip;
                });
                continue;
            }
#endif
            append(effect);
        }
        mixer_.finish(dest,n);
        base+=n;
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
#if !defined(IFSCAPE_RELEASE) && !defined(__EMSCRIPTEN__)
    Json callback;
    if (output_) {
        Device::Budget copy;
        {
            const std::lock_guard guard(output_->binding);
            copy = output_->budget;
        }
        callback = copy.describe();
    }
#endif
    const std::lock_guard guard(lock_);
    Json status={{"activated",bool(output_)},{"decodedBytes",decodedBytes_},{"clips",clips_.size()},
            {"requests",requests_},{"music",song_},{"volume",master_},{"loop",music_.loop}};
    streamStats(status);
    mixer_.stats(status);
#ifdef _WIN32
    status["headphones"] = headphoneStats();
#else
    status["headphones"] = {{"supported", false}, {"enabled", false}};
#endif
    status["preparations"]=preparations_;
#if defined(__EMSCRIPTEN__) && !defined(IFSCAPE_RELEASE)
    size_t ready=0;
    for (const auto& item:pending_) if (item.written==item.clip->frames) ++ready;
    status["preparedClips"]=ready;
    status["pendingBufferBytes"]=pendingBytes_;
    status["bufferBytes"]=output_ ? audioBytes(output_->id,0) : 0;
    status["idleBufferBytes"]=output_ ? audioBytes(output_->id,1) : 0;
    if (output_) {
        const int outgoing=audioOutgoing(output_->id);
        status["handoff"]={{"active",outgoing>=0},{"outgoingBytes",std::max(outgoing,0)},
            {"combinedBytes",audioBytes(output_->id,0)+std::max(outgoing,0)},
            {"previousBytes",handoff_.oldBytes},{"previousPreparedBytes",handoff_.oldWarmBytes},
            {"startupBytes",handoff_.needed},
            {"stagedBytes",handoff_.oldBytes+handoff_.needed-handoff_.sharedBytes},
            {"stagedTotalBytes",handoff_.oldBytes+handoff_.oldWarmBytes+handoff_.needed-
                                 handoff_.sharedBytes-handoff_.warmBytes},
            {"borrowedClips",handoff_.borrowed},{"sharedBytes",handoff_.sharedBytes},
            {"preparedBytes",handoff_.warmBytes},{"stageMs",handoff_.stageMs},
            {"retained",handoff_.retained},{"rejectedBytes",handoff_.rejected}};
    }
    if (output_ && mixer_.active()) {
        static constexpr const char* modes[]={"off","loading","worklet","convolution"};
        status["reverb"]["backend"]=modes[audioRoomMode(output_->id)];
        if (silentMonitor_) {
            for (int i=0;i<4;++i)
                status["buses"][audio::busName(AudioBus(i))]["sampledPeak"]=audioBusPeak(output_->id,i);
            status["reverb"]["sampledPeak"]=audioBusPeak(output_->id,4);
        }
    }
#endif
    auto& tracks=status["loops"]=Json::array();
    for (unsigned slot=0;slot<allSlots;++slot) {
        const auto& voice=loops_[slot];
        if (!voice.clip) continue;
        for (const auto& [file,clip]:clips_) if (&clip==voice.clip) {
            const Vec3 v=voice.target;
            const float gain=std::max(v.x,v.y);
            tracks.push_back({{"slot",slot},{"file",file},{"gain",gain},{"pan",gain?(v.y-v.x)/gain:0},
                              {"rate",v.z},{"fade",float(voice.duration)/rate}});
            audio::annotate(tracks.back(),voice.route.target());
            break;
        }
    }
#ifndef __EMSCRIPTEN__
    status["mixedFrames"]=mixedFrames_;
    status["signalPeak"]=peak_;
#ifndef IFSCAPE_RELEASE
    status["channelPeaks"]=channelPeaks_;
    status["clippedSamples"]=clippedSamples_;
    if (output_)
        status["callback"] = std::move(callback);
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
