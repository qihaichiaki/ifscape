#include "audio.hpp"
#include <algorithm>
#include <cmath>
#include <utility>
#include <windows.h>
#include <xapo.h>
#include <hrtfapoapi.h>
#include <wrl/client.h>

// The Windows HRTF consumes exactly 1024 mono samples per call. Render ahead
// within each point source so a new impact can start in the current callback,
// even if a device (or a WAV capture) asks for a much smaller chunk.
namespace ifscape {
namespace {
void checked(HRESULT result) {
    if (FAILED(result))
        throw std::runtime_error("Windows HRTF initialization failed (" +
                                 std::to_string(static_cast<unsigned long>(result)) + ")");
}
} // namespace
struct Sound::Binaural {
    static constexpr uint32_t count = 1024;
    Microsoft::WRL::ComPtr<IXAPO> processor;
    Microsoft::WRL::ComPtr<IXAPOHrtfParameters> parameters;
    alignas(16) float mono[count]{};
    alignas(16) float samples[2 * count]{};
    // Store the exact phase of each queued loop sample. An update to the
    // pitch ramp must not seek across the already generated audio.
    double phase[count]{};
    Vec2 stereo[count]{};
    audio::Ramp blend{1};
    bool stereoOnly() const { return blend.target == 0 && !blend.left(); }
    unsigned offset{count};
    unsigned lead{};
    bool fault{};
    bool open() {
        HrtfDistanceDecay decay{CustomDecay, 0, -96, 1, FLT_MAX};
        HrtfApoInit init{&decay, nullptr};
        const auto result = CreateHrtfApo(&init, &processor);
        if (result == E_NOTIMPL)
            return false;
        checked(result);
        checked(processor.As(&parameters));
        WAVEFORMATEX in{WAVE_FORMAT_IEEE_FLOAT, 1, rate, rate * 4, 4, 32, 0};
        WAVEFORMATEX out{WAVE_FORMAT_IEEE_FLOAT, 2, rate, rate * 8, 8, 32, 0};
        XAPO_LOCKFORPROCESS_BUFFER_PARAMETERS source{&in, count}, target{&out, count};
        checked(processor->LockForProcess(1, &source, 1, &target));
        locked = true;
        checked(parameters->SetEnvironment(Outdoors));
        checked(parameters->SetSourceGain(0));
        return true;
    }
    ~Binaural() {
        if (locked)
            processor->UnlockForProcess();
    }
    void impact(const Clip& clip, size_t cursor, float speed, Block prefix = {}) {
        Reader reader(clip);
        if (prefix.pcm)
            reader.page = prefix;
        const double end = double(clip.samples / 2);
        for (size_t j = lead; j < count; ++j) {
            const double p = double(cursor + j - lead) * speed;
            const auto sample = p < end ? reader.sample(p, speed, false) : Vec2(0);
            mono[j] = (sample.x + sample.y) * .5f;
        }
    }
    void submit(Vec3 direction) noexcept {
        // Keep stereo width from the authored balancer. At the listener the
        // image contracts to the middle instead of flipping left and right.
        const float z = std::sqrt(std::max(0.f, 1 - direction.x * direction.x - direction.y * direction.y));
        const HrtfPosition relative{direction.x, direction.y, direction.z > 0 ? z : -z};
        XAPO_PROCESS_BUFFER_PARAMETERS input{mono, XAPO_BUFFER_VALID, count};
        XAPO_PROCESS_BUFFER_PARAMETERS output{samples, XAPO_BUFFER_VALID, count};
        offset = std::exchange(lead, 0u);
        if (FAILED(parameters->SetSourcePosition(&relative)))
            fault = true;
        if (!fault)
            processor->Process(1, &input, 1, &output, TRUE);
        if (output.ValidFrameCount != count)
            fault = true;
        if (fault || output.BufferFlags == XAPO_BUFFER_SILENT)
            std::fill_n(samples, 2 * count, 0.f);
    }

  private:
    bool locked{};
};

std::shared_ptr<Sound::Binaural> Sound::newPointSource() {
    std::shared_ptr<Binaural> instance;
    if (!standby_.empty()) {
        instance = std::move(standby_.back());
        standby_.pop_back();
    } else {
        instance = std::make_shared<Binaural>();
        if (!instance->open())
            throw std::runtime_error("Windows HRTF unavailable");
    }
    // Slide the first input block over silence, then consume just its valid
    // suffix. Eight cohorts keep simultaneous starts from synchronizing all
    // subsequent 1024-frame refills. This changes no source's onset time.
    instance->lead = (nextPhase_++ * 5u % 8u) * (Binaural::count / 8);
    return instance;
}
std::shared_ptr<Sound::Binaural> Sound::prepareImpact(const Clip& clip, float speed, Vec3 direction) {
    auto prepared = newPointSource();
    // Decoded clips are immutable. For streams, reuse a resident first page
    // if it covers every filter tap. Run the actual DSP outside the lock.
    if (clip.pcm)
        prepared->impact(clip, 0, speed);
    else {
        const std::unique_lock guard(lock_, std::try_to_lock);
        if (!guard.owns_lock())
            return prepared;
        const auto prefix = clip.cachedStart();
        const auto last = size_t((Binaural::count - prepared->lead - 1) * double(speed) * clip.ratio);
        if (prefix.count < std::min(clip.frames, last + 1 + Reader::filterHalf))
            return prepared;
        prepared->impact(clip, 0, speed, prefix);
    }
    prepared->submit(direction);
    return prepared;
}
void Sound::seekImpact(Voice& voice) {
    if (!voice.clip)
        voice.ears.reset();
    else if (voice.ears->offset != Binaural::count) {
        auto fresh = std::make_shared<Binaural>();
        if (!fresh->open())
            throw std::runtime_error("Windows HRTF unavailable");
        voice.ears = std::move(fresh);
    }
}
bool Sound::headphones(bool enabled, unsigned ready) {
    if (enabled) {
        if (!ready || ready > effects_.size() + allSlots)
            throw std::invalid_argument("headphone prewarm count must be between 1 and 56");
        // Warm the system DSP outside the mixer lock. The first Windows
        // instance can be expensive. A fresh processor per new source also
        // avoids carrying room reflections across unrelated clips on Reset.
        if (standby_.size() > ready)
            standby_.resize(ready);
        while (standby_.size() < ready) {
            auto device = std::make_shared<Binaural>();
            if (!device->open())
                return false;
            standby_.push_back(std::move(device));
        }
    } else
        standby_.clear();
    if (enabled == headphones())
        return enabled;
    std::array<std::shared_ptr<Binaural>, allSlots> next;
    if (enabled) {
        for (size_t i = 0; i < loops_.size(); ++i)
            if (loops_[i].clip && loops_[i].route.direction && !loops_[i].ears)
                next[i] = newPointSource();
    }
    {
        const std::lock_guard guard(lock_);
        headphoneMode_ = enabled;
        for (size_t i = 0; i < loops_.size(); ++i) {
            auto& ears = loops_[i].ears;
            if (next[i]) {
                ears.swap(next[i]);
                ears->blend = audio::Ramp(0);
            }
            if (ears)
                ears->blend.set(enabled ? 1.f : 0.f, rate / 40);
        }
    }
#ifndef IFSCAPE_RELEASE
    if (trace)
        trace->push({{"kind", "headphones"}, {"enabled", enabled}, {"ready", standby_.size()}});
#endif
    return enabled;
}
void Sound::collectHeadphones() {
    if (!finishedPoints_.load(std::memory_order_relaxed))
        return;
    // Never destroy a system DSP object from the audio callback.
    std::array<std::shared_ptr<Binaural>, std::tuple_size_v<decltype(effects_)> + 2 * allSlots> retired;
    size_t n = 0;
    const std::lock_guard guard(lock_);
    finishedPoints_.store(false, std::memory_order_relaxed);
    for (auto& v : effects_)
        if (v.ears && !v.clip)
            retired[n++] = std::move(v.ears);
    for (auto& v : loopTails_)
        if (v.ears && (!v.clip || v.ears->stereoOnly()))
            retired[n++] = std::move(v.ears);
    for (auto& v : loops_)
        if (v.ears && v.ears->stereoOnly())
            retired[n++] = std::move(v.ears);
}
void Sound::skipLoopMode(LoopVoice& v, uint32_t frames) {
    if (!v.ears)
        return;
    v.ears->blend.advance(frames);
    if (!v.clip || v.ears->stereoOnly())
        v.ears.reset();
}
bool Sound::pointSource(Voice& v, float* out, float* source, size_t frames) {
    auto& h = *v.ears;
    const double end = double(v.clip->samples / 2);
    const auto stop = size_t(std::ceil(end / v.speed)) + Binaural::count;
    const float gain = std::max(v.left, v.right);
    for (size_t i = 0; i < frames; ++i) {
        const size_t cursor = v.cursor / 2;
        if (h.offset == Binaural::count) {
            h.impact(*v.clip, cursor, v.speed);
            h.submit(*v.route.direction);
        }
        // Let the direct impulse and the first return finish after the dry
        // source runs out, then release the very quiet outdoor tail smoothly.
        const float weight = gain * std::min(1.f, float(stop - cursor) / 192);
        if (source)
            source[i] = weight * h.mono[h.offset];
        out[2 * i] += weight * h.samples[2 * h.offset];
        out[2 * i + 1] += weight * h.samples[2 * h.offset + 1];
        ++h.offset;
        v.cursor += 2;
        if (v.cursor / 2 >= stop) {
            v.clip = nullptr;
            finishedPoints_.store(true, std::memory_order_relaxed);
            return true;
        }
    }
    return false;
}
bool Sound::pointSource(LoopVoice& v, float* out, float* source, size_t frames, bool tail) {
    auto& h = *v.ears;
    if (tail)
        frames = std::min(frames, size_t(v.duration - v.elapsed));
    const float first = std::max(v.from.x, v.from.y), last = std::max(v.target.x, v.target.y);
    for (size_t i = 0; i < frames; ++i) {
        if (h.offset == Binaural::count) {
            Reader reader(*v.clip);
            double position = v.position;
            const auto length = double(v.clip->samples / 2);
            for (size_t j = h.lead; j < Binaural::count; ++j) {
                const auto step = v.elapsed + j - h.lead;
                double speed = v.target.z;
                if (step < v.duration)
                    speed = v.from.z + (double(v.target.z) - v.from.z) * step / v.duration;
                const Vec2 s = reader.sample(position, speed, true);
                h.stereo[j] = s;
                h.mono[j] = (s.x + s.y) * .5f;
                position += speed;
                while (position >= length)
                    position -= length;
                h.phase[j] = position;
            }
            h.submit(*v.route.direction);
        }
        // Gain and bus ramps apply to delivered samples, not queued ones.
        const float gain = v.elapsed < v.duration ? first + (last - first) * (float(v.elapsed) / v.duration) : last;
        float left = gain * h.samples[2 * h.offset], right = gain * h.samples[2 * h.offset + 1];
        float send = gain * h.mono[h.offset];
        // Changing output mode should not reset playback, even half way
        // through a pitch ramp. Both paths read the very same queued phase.
        if (h.blend.left() || h.stereoOnly()) {
            const auto level = v.current();
            const auto sample = h.stereo[h.offset];
            const float dryL = level.x * sample.x, dryR = level.y * sample.y;
            const float t = h.blend.value();
            const float weight = t * t * (3 - 2 * t);
            left = std::lerp(dryL, left, weight);
            right = std::lerp(dryR, right, weight);
            send = std::lerp((dryL + dryR) * .5f, send, weight);
            h.blend.advance(1);
        }
        if (source)
            source[i] = send;
        out[2 * i] += left;
        out[2 * i + 1] += right;
        v.position = h.phase[h.offset++];
        if (v.elapsed < v.duration)
            ++v.elapsed;
    }
    if (tail && v.elapsed == v.duration)
        v.clip = nullptr;
    if (!v.clip || h.stereoOnly()) {
        finishedPoints_.store(true, std::memory_order_relaxed);
    }
    return !v.clip;
}
Json Sound::headphoneStats() const {
    unsigned active = 0, failures = 0, retained = 0;
    const auto visit = [&](const auto& voices) {
        for (const auto& v : voices)
            if (v.ears) {
                ++retained;
                active += v.clip != nullptr;
                failures += v.ears->fault;
            }
    };
    visit(effects_);
    visit(loops_);
    visit(loopTails_);
    return {
        {"supported", true}, {"enabled", headphones()}, {"backend", "Windows HRTF"}, {"blockFrames", Binaural::count},
        {"active", active},  {"retained", retained},    {"ready", standby_.size()},  {"failures", failures}};
}
} // namespace ifscape
