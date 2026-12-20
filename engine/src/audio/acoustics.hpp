#pragma once
#include <ifscape/ifscape.hpp>
#include <algorithm>
#include <array>
#include <type_traits>

namespace ifscape::audio {
struct Balance {
    float gain;
    Vec3 direction;
};
Balance cameraBalance(Vec3 source, const Camera3D& listener, float gain, float range);
void validate(AudioMix route);
const char* busName(AudioBus bus);
void annotate(Json& cue,AudioMix route,AudioBus fallback=AudioBus::Effects);

struct Ramp {
    float from{}, target{};
    uint32_t length{}, elapsed{};
    explicit Ramp(float value=0) : from(value),target(value) {}
    float value() const {
        return elapsed==length ? target : from+(target-from)*(float(elapsed)/length);
    }
    void set(float next,uint32_t frames) {
        from=value();
        target=next;
        length=frames;
        elapsed=0;
    }
    uint32_t left() const { return length-elapsed; }
    void advance(uint32_t frames) { elapsed+=std::min(frames,left()); }
};

struct Route {
    AudioBus bus=AudioBus::Effects;
    Ramp send{}, occlusion{}, dry{1};
    Vec2 low{0};
    std::optional<Vec3> direction;
    AudioMix target() const { return {bus, send.target, occlusion.target, dry.target, direction}; }
    AudioMix current() const { return {bus, send.value(), occlusion.value(), dry.value(), direction}; }
    void set(AudioMix next,uint32_t frames=0);
    void advance(uint32_t frames) { send.advance(frames); occlusion.advance(frames); dry.advance(frames); }
};

// Allocated on demand on the simulation thread. Ordinary dry projects do
// not need a block buffer, DSP delay lines, bus summation or per-voice EQ.
class Mixer {
    struct Room;
    struct Lane {
        Ramp gain{1};
        float peak{};
        Vec2 tail{0};
    };
    std::array<Lane,4> lanes_;
    std::unique_ptr<Room> processor_;
    bool enabled_{};
    float wetPeak_{};
    static constexpr size_t capacity=800;
    struct Buffer {
        std::array<float,2*capacity> stereo;
        std::array<float,capacity> send;
    };
    struct Block {
        std::array<Buffer,4> bus;
        std::array<float,2*capacity> scratch;
        std::array<float, capacity> source;
    };
    std::unique_ptr<Block> block_;
    void route(Buffer& target, Route& route, size_t frames, const float* source);

  public:
    Ramp wet;
    Reverb room;
    Mixer();
    ~Mixer();
    void enable();
    bool active() const { return enabled_; }
    bool setBus(AudioBus bus,float gain,uint32_t frames);
    bool setRoom(Reverb next,uint32_t frames);
    const Ramp& bus(unsigned index) const { return lanes_[index].gain; }
    void advance(uint32_t frames);
    void stats(Json& status) const;
    size_t begin(size_t remaining);
    template<class F>
    void append(Route& voice,float* out,size_t frames,F render) {
        // A point source supplies the signal before the listener's head
        // colours it. Its room send should not change when the player turns.
        constexpr bool point = std::is_invocable_v<F, float*, float*>;
        const auto draw = [&](float* stereo, float* mono = nullptr) {
            if constexpr (point)
                return render(stereo, mono);
            else
                return render(stereo);
        };
        if (!block_) {
            draw(out);
            return;
        }
        auto& lane=block_->bus[size_t(voice.bus)];
        if (!voice.send.target && !voice.send.value() && !voice.occlusion.target && !voice.occlusion.value() &&
            voice.dry.target==1 && voice.dry.value()==1) {
            draw(lane.stereo.data());
            return;
        }
        std::fill_n(block_->scratch.data(),frames*2,0.f);
        float* source = nullptr;
        if (point && (voice.send.target || voice.send.value())) {
            source = block_->source.data();
            std::fill_n(source, frames, 0.f);
        }
        const bool ended = draw(block_->scratch.data(), source);
        route(lane, voice, frames, source);
        if (ended) lanes_[size_t(voice.bus)].tail+=voice.low*(.38f*voice.occlusion.value()*voice.dry.value());
    }
    void finish(float* out,size_t frames);
};
} // namespace ifscape::audio
