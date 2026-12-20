#include "acoustics.hpp"
#include <cmath>
#include <stdexcept>

namespace ifscape::audio {
namespace {
constexpr std::array<const char*,4> names{"effects","music","dialogue","ui"};
constexpr float sampleRate=48000;
constexpr float obstructionPole=.86589669854f; // exp(-2 pi 1100 / 48000)
void checkBus(AudioBus bus) {
    if (size_t(bus)>=names.size()) throw std::invalid_argument("invalid audio bus");
}
bool level(float value) { return value>=0 && value<=1; }
float peak(float previous,float l,float r) {
    return std::max(previous,std::max(std::abs(l),std::abs(r)));
}
} // namespace

const char* busName(AudioBus bus) { return names[size_t(bus)]; }
void validate(AudioMix route) {
    checkBus(route.bus);
    if (route.direction && !(glm::length(*route.direction) <= 1.00001f))
        throw std::invalid_argument("listener direction must be finite with length at most 1");
    if (!level(route.send) || !level(route.occlusion) || !level(route.dry))
        throw std::invalid_argument("reverb send, occlusion and dry gain must be in [0,1]");
}
void annotate(Json& cue,AudioMix route,AudioBus fallback) {
    if (route.bus!=fallback) cue["bus"]=names[size_t(route.bus)];
    if (route.send) cue["send"]=route.send;
    if (route.occlusion) cue["occlusion"]=route.occlusion;
    if (route.dry!=1) cue["dry"]=route.dry;
}
void Route::set(AudioMix next,uint32_t frames) {
    bus=next.bus;
    direction = next.direction;
    send.set(next.send,frames);
    occlusion.set(next.occlusion,frames);
    dry.set(next.dry,frames);
}

struct Mixer::Room {
#ifndef __EMSCRIPTEN__
    // Four serial Schroeder allpasses diffuse the first return before
    // eight mutually coupled delay lines. Use one contiguous ring store.
    static constexpr std::array<size_t,12> lengths{
        277,397,631,839,743,1153,1361,1759,1973,2273,2531,2777
    };
    static constexpr auto offsets=[] {
        std::array<size_t,13> values{};
        for (size_t i=0;i<lengths.size();++i) values[i+1]=values[i]+lengths[i];
        return values;
    }();
    static constexpr std::array<float,4> diffusion{.62f,.61f,-.62f,.66f};
    std::array<float,offsets.back()> data{};
    std::array<size_t,12> cursor{};
    std::array<float,5761> pre{};
    std::array<float,8> low{},high{},filtered{};
    size_t head{}, previous{}, delay{};
    Ramp blend{1};

    void set(const Reverb& r,uint32_t frames) {
        // The attenuation of each feedback path scales with its length,
        // so the low-frequency -60 dB time is independent of the path.
        for (size_t j=0;j<8;++j) {
            const float power=-3*float(lengths[j+4])/(sampleRate*r.decay);
            low[j]=std::pow(10.f,power);
            high[j]=std::pow(10.f,power/r.hfRatio);
        }
        previous=delay;
        delay=size_t(std::round(r.preDelay*sampleRate));
        blend=Ramp(0);
        blend.set(1,delay==previous ? 0 : frames);
    }

    inline float read(size_t i) const { return data[offsets[i]+cursor[i]]; }
    inline void write(size_t i,float value) {
        data[offsets[i]+cursor[i]]=std::abs(value)<1e-20f ? 0.f : value;
        if (++cursor[i]==lengths[i]) cursor[i]=0;
    }
    Vec2 sample(float input) {
        pre[head]=input*.5f;
        float v=pre[(head+pre.size()-delay)%pre.size()];
        if (blend.left()) {
            const auto old=pre[(head+pre.size()-previous)%pre.size()];
            v=old+(v-old)*blend.value();
            blend.advance(1);
        }
        if (++head==pre.size()) head=0;
        for (size_t i=0;i<4;++i) {
            const float tap=read(i), next=v+diffusion[i]*tap;
            write(i,next);
            v=tap-diffusion[i]*next;
        }
        // Householder reflection I - 2/8 11^T costs one sum and one
        // subtraction per line. Only the damping filters dissipate energy.
        constexpr float pole=.65778376882f; // exp(-2 pi 3200 / 48000)
        float sum=0,l=0,r=0;
        std::array<float,8> feedback{};
        for (size_t j=0;j<8;++j) {
            const float tap=read(j+4);
            l+=j&4 ? tap : -tap;
            r+=j&2 ? tap : -tap;
            filtered[j]=tap+(filtered[j]-tap)*pole;
            feedback[j]=high[j]*tap+(low[j]-high[j])*filtered[j];
            sum+=feedback[j];
        }
        const float common=v-.25f*sum;
        for (size_t j=0;j<8;++j) write(j+4,common+feedback[j]);
        return Vec2(l,r)*.204f;
    }
#endif
};

Mixer::Mixer()=default;
Mixer::~Mixer()=default;
void Mixer::enable() {
    if (enabled_) return;
#ifndef __EMSCRIPTEN__
    block_=std::make_unique_for_overwrite<Block>();
#endif
    enabled_=true;
}

bool Mixer::setBus(AudioBus bus,float gain,uint32_t frames) {
    checkBus(bus);
    if (!level(gain)) throw std::invalid_argument("bus gain must be in [0,1]");
    auto& fader=lanes_[size_t(bus)].gain;
    if (enabled_ && fader.target==gain && fader.length==frames) return false;
    enable();
    fader.set(gain,frames);
    return true;
}

bool Mixer::setRoom(Reverb next,uint32_t frames) {
    if (!level(next.gain) || !(next.decay>=.2f && next.decay<=6) ||
        !(next.hfRatio>=.1f && next.hfRatio<=1) || !(next.preDelay>=0 && next.preDelay<=.12f))
        throw std::invalid_argument("reverb requires gain [0,1], decay [.2,6], hfRatio [.1,1], preDelay [0,.12]");
    if (enabled_ && next==room && wet.length==frames) return false;
    enable();
#ifndef __EMSCRIPTEN__
    if (next.gain>0) {
        const bool cold=!processor_ || !(wet.value() || wet.target);
        if (cold) processor_=std::make_unique<Room>();
        // Moving through a soft edge changes gain frequently. Preserve any
        // in-flight pre-delay transition until the room shape changes.
        if (cold || room.hfRatio!=next.hfRatio || room.decay!=next.decay || room.preDelay!=next.preDelay)
            processor_->set(next,cold ? 0 : frames);
    }
#endif
    room=next;
    wet.set(next.gain,frames);
    return true;
}

void Mixer::advance(uint32_t frames) {
    if (!enabled_) return;
    for (auto& lane:lanes_) lane.gain.advance(frames);
    wet.advance(frames);
#ifndef __EMSCRIPTEN__
    if (processor_) processor_->blend.advance(frames);
#endif
}

size_t Mixer::begin(size_t remaining) {
    if (!block_) return remaining;
    const auto frames=std::min(remaining,capacity);
    for (size_t n=0;n<lanes_.size();++n) {
        auto& lane=block_->bus[n];
        std::fill_n(lane.stereo.data(),frames*2,0.f);
        std::fill_n(lane.send.data(),frames,0.f);
        // Sum the short release of retired low passes per bus. The end
        // of a callback must not cut an impulse off or depend on its size.
        auto& tail=lanes_[n].tail;
        for (size_t i=0;i<frames && tail!=Vec2(0);++i) {
            tail*=obstructionPole;
            if (std::max(std::abs(tail.x),std::abs(tail.y))<1.e-20f) tail=Vec2(0);
            lane.stereo[2*i]=tail.x;
            lane.stereo[2*i+1]=tail.y;
        }
    }
    return frames;
}

void Mixer::route(Buffer& lane, Route& voice, size_t frames, const float* source) {
    // A single-pole low pass at 1100 Hz, mixed with the open path. The
    // unoccluded signal reaches the room even when the direct ray is blocked.
    for (size_t i=0;i<frames;++i) {
        const Vec2 dry(block_->scratch[2*i],block_->scratch[2*i+1]);
        const float blocked=voice.occlusion.value();
        voice.low=dry+(voice.low-dry)*obstructionPole;
        const Vec2 direct=(dry*(1-blocked)+voice.low*(.38f*blocked))*voice.dry.value();
        lane.stereo[2*i]+=direct.x;
        lane.stereo[2*i+1]+=direct.y;
        lane.send[i] += (source ? source[i] : (dry.x + dry.y) * .5f) * voice.send.value();
        voice.advance(1);
    }
}

void Mixer::finish(float* out,size_t frames) {
    if (!block_) return;
    for (size_t i=0;i<frames;++i) {
        float l=0,r=0,send=0;
        for (size_t n=0;n<lanes_.size();++n) {
            const auto& data=block_->bus[n];
            auto& lane=lanes_[n];
            const float gain=lane.gain.value();
            const float a=data.stereo[2*i]*gain, b=data.stereo[2*i+1]*gain;
            l+=a;
            r+=b;
            send+=data.send[i]*gain;
            lane.gain.advance(1);
#ifndef IFSCAPE_RELEASE
            lane.peak=peak(lane.peak,a,b);
#endif
        }
#ifndef __EMSCRIPTEN__
        if (processor_ && (wet.target || wet.left())) {
            const auto extra=processor_->sample(send)*wet.value();
            l+=extra.x;
            r+=extra.y;
#ifndef IFSCAPE_RELEASE
            wetPeak_=peak(wetPeak_,extra.x,extra.y);
#endif
        }
#endif
        wet.advance(1);
        out[2*i]=l;
        out[2*i+1]=r;
    }
}

void Mixer::stats(Json& status) const {
    if (!enabled_) return;
    for (size_t i=0;i<lanes_.size();++i) {
        auto& item=status["buses"][names[i]];
        item["gain"]=lanes_[i].gain.target;
#if !defined(IFSCAPE_RELEASE) && !defined(__EMSCRIPTEN__)
        item["peak"]=lanes_[i].peak;
#endif
    }
    auto& result=status["reverb"];
    result={{"gain",room.gain},{"decay",room.decay},{"hfRatio",room.hfRatio},{"preDelay",room.preDelay}};
#if !defined(IFSCAPE_RELEASE) && !defined(__EMSCRIPTEN__)
    result["peak"]=wetPeak_;
#endif
}
} // namespace ifscape::audio
