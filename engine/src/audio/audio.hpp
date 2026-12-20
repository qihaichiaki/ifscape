#pragma once
#include "assets/assets.hpp"
#include "acoustics.hpp"
#include <array>
#include <atomic>
#include <mutex>
#include <stdexcept>

namespace ifscape {
namespace audio { class AcousticScene; }
class Sound final : public Audio {
    struct Device;
    struct CloseDevice { void operator()(Device*) const; };
public:
    // Move-only because a playback device has exactly one callback target.
    using Output=std::unique_ptr<Device,CloseDevice>;
    static Output prepareOutput();
    explicit Sound(Assets& assets, const Sound* reuse=nullptr);
    ~Sound() override;
    Sound(const Sound&) = delete;
    Sound& operator=(const Sound&) = delete;
    void preload(const std::string& file);
    void prepare(const std::string& file) override;
#ifdef _WIN32
    bool headphones(bool enabled, unsigned ready = 4) override;
    bool headphones() const override { return headphoneMode_; }
    void collectHeadphones();
#endif
    void bus(AudioBus bus,float gain,float rampSeconds=.06f) override;
    void reverb(Reverb room,float rampSeconds=.18f) override;
#ifdef __EMSCRIPTEN__
    void pumpPreparation();
    struct HandoffFailure : std::runtime_error { using std::runtime_error::runtime_error; };
    // Validate and build a silent candidate before the session is committed.
    void stageHandoff(Sound& previous,bool entering);
#endif
    void play(const std::string& file,float volume=1,float pan=0) override { play(file,volume,pan,1); }
    void play(const std::string& file,float volume,float pan,float speed) override { play(file,volume,pan,speed,{}); }
    void play(const std::string& file,float volume,float pan,float speed,AudioMix mix) override;
    void spatial(const std::string& file,Vec3 source,Vec3 listener,float volume=1,float range=18) override;
    void loop(unsigned slot,const std::string& file,float gain=1,float pan=0,
              float speed=1,float rampSeconds=.04f) override { loop(slot,file,gain,pan,speed,rampSeconds,{}); }
    void loop(unsigned slot,const std::string& file,float gain,float pan,
              float speed,float rampSeconds,AudioMix mix) override;
    void stopLoop(unsigned slot,float fadeSeconds=.12f) override;
    void music(const std::string& file,float volume=.5f,bool loop=true) override { music(file,volume,loop,0); }
    void stopMusic() override { stopMusic(0); }
    void music(const std::string& file,float volume,bool loop,float fadeSeconds) override {
        music(file,volume,loop,fadeSeconds,{AudioBus::Music});
    }
    void music(const std::string& file,float volume,bool loop,float fadeSeconds,AudioMix mix) override;
    void stopMusic(float fadeSeconds) override;
    void volume(float master) override;
    bool activate(bool silentMonitor=false,Output prepared={});
#if defined(IFSCAPE_DEV) && !defined(__EMSCRIPTEN__)
    void leaveMonitor() {
        const std::lock_guard guard(lock_);
        silentMonitor_ = false;
    }
#endif
    void transferDevice(Sound& previous);
    static size_t liveDecodedBytes();
    size_t clipCount() const { return clips_.size(); }
    Json stats() const;
    struct Levels {
        std::array<float,2> peaks{};
        uint64_t clippedSamples{};
    };
    // The Windows test host can also consume the block's pre-clamp levels.
    Levels mix(float* stereo,size_t frames);
#ifndef IFSCAPE_RELEASE
    // Used only before a paced replay starts its device. No PCM is mixed
    // during the fast prefix, and no samples enter the interval peak meter.
    void skipReplayTick();
    Json replayVoices() const;
#ifdef __EMSCRIPTEN__
    void sampleMonitor();
#endif
    // Only the simulation thread emits cues. Device mixing is never observed.
    struct Trace {
        uint64_t tick{};
        bool overflow{};
        Json events = Json::array();
        void push(Json cue) {
            if (events.size()>=65536) { overflow=true; return; }
            cue["tick"]=tick;
            events.push_back(std::move(cue));
        }
    };
    Trace* trace{};
#endif
    static constexpr int rate = 48000;
private:
    friend class audio::AcousticScene;
    static constexpr unsigned sceneSlots=8, allSlots=maxLoops+sceneSlots;
    bool manualRoom_{};
    void setRoom(Reverb,float fade,std::optional<std::string_view> zone=std::nullopt);
    void setLoop(unsigned,const std::string&,float gain,float pan,float speed,float fade,AudioMix,std::string_view);
    void clearLoop(unsigned,float fade,std::string_view);
    struct Pages;
    struct Block {
        const float* pcm{};
        size_t first{}, count{};
    };
    struct Clip {
        std::shared_ptr<const float[]> pcm;
        std::shared_ptr<Pages> pages;
        size_t samples{};  // logical 48 kHz interleaved samples, also used by replay
        size_t frames{};   // actual source frames in PCM or a paged stream
        unsigned frequency{rate};
        double ratio{1};
        size_t decoded{}, decoder{};
        Block block(size_t frame) const noexcept;
        Block cachedStart() const noexcept;
#ifdef __EMSCRIPTEN__
        bool equivalent(const Clip& other) const;
#endif
    };
    struct Reader {
        static constexpr int filterHalf = 12;
        const Clip& clip;
        Block page;
        explicit Reader(const Clip& c) : clip(c),page{c.pcm.get(),0,c.pcm ? c.frames : 0} {}
        const float* at(size_t frame) noexcept {
            if (frame-page.first>=page.count) page=clip.block(frame);
            return page.pcm+2*(frame-page.first);
        }
        Vec2 sample(double position,double speed,bool wrap,const float* filter=nullptr);
    };
    void streamStats(Json& status) const;
#ifdef __EMSCRIPTEN__
    bool openWeb(bool monitor,Output prepared,Sound* previous,bool entering);
    void prepareBuffer(const Clip& clip,uintptr_t previous=0,uintptr_t shared=0);
#ifndef IFSCAPE_RELEASE
    struct Handoff {
        uint64_t needed{}, rejected{}, retained{};
        size_t oldBytes{}, oldWarmBytes{}, sharedBytes{}, warmBytes{}, borrowed{};
        double stageMs{};
    } handoff_;
#endif
    struct Pending {
        const Clip* clip;
        size_t written{};
    };
    std::vector<Pending> pending_;
    size_t pendingBytes_{};
#endif
#ifdef _WIN32
    struct Binaural;
    bool headphoneMode_{};
    std::vector<std::shared_ptr<Binaural>> standby_;
    unsigned nextPhase_{};
    std::shared_ptr<Binaural> newPointSource();
    std::shared_ptr<Binaural> prepareImpact(const Clip&, float, Vec3);
#endif
    struct Voice {
        const Clip* clip{};
        size_t cursor{};
        float left{}, right{};
        bool loop{};
        float envelopeStart{1};
        uint32_t duration{}, elapsed{};
        bool outgoing{};
        audio::Route route{};
        float speed{1};
#ifdef _WIN32
        std::shared_ptr<Binaural> ears{};
#endif
#if !defined(IFSCAPE_RELEASE) || defined(__EMSCRIPTEN__)
        double sourceFrame() const { return double(cursor/2)*speed; }
#endif
        float envelope() const {
            if (!duration) return 1;
            const float to=outgoing ? 0.f : 1.f;
            return envelopeStart+(to-envelopeStart)*(float(elapsed)/duration);
        }
    };
    struct LoopVoice {
        const Clip* clip{};
        double position{}; // fractional source frames, wrapped at clip length
        Vec3 from{0,0,1}, target{0,0,1}; // left, right and playback rate
        audio::Route route{};
        uint32_t duration{}, elapsed{};
#ifdef _WIN32
        std::shared_ptr<Binaural> ears{};
#endif
        Vec3 current() const;
        void ramp(Vec3 next,uint32_t frames);
        void advance(size_t frames);
        void mix(float* out,size_t frames,bool tail);
    };
    void retireLoop(unsigned slot,uint32_t frames);
    std::array<LoopVoice,allSlots> loops_{},loopTails_{};
#ifdef _WIN32
    std::atomic_bool finishedPoints_{};
    static void seekImpact(Voice&);
    static void skipLoopMode(LoopVoice&, uint32_t);
    bool pointSource(Voice&, float*, float*, size_t);
    bool pointSource(LoopVoice&, float*, float*, size_t, bool);
    Json headphoneStats() const;
#endif
    void retireMusic(uint32_t frames);
    Assets& assets_;
    std::map<std::string,Clip> clips_;
    Output output_;
    audio::Mixer mixer_;
    std::array<Voice,32> effects_{};
#ifndef __EMSCRIPTEN__
    struct Resampler;
    std::array<std::unique_ptr<Resampler>,32> resamplers_{};
#endif
    Voice music_{};
    std::array<Voice,2> tails_{};
    std::string song_;
    float master_ = 1;
    size_t next_ = 0, decodedBytes_ = 0;
    size_t decoderBytes_ = 0;
    uint64_t requests_ = 0;
    uint64_t preparations_ = 0;
    uint64_t mixedFrames_ = 0;
    float peak_ = 0;
#ifndef IFSCAPE_RELEASE
    std::array<float,2> channelPeaks_{};
#ifndef __EMSCRIPTEN__
    uint64_t clippedSamples_ = 0;
#endif
#endif
    bool silentMonitor_ = false;
    mutable std::mutex lock_;
};
} // namespace ifscape
