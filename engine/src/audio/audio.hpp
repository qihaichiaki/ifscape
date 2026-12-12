#pragma once
#include "core/assets.hpp"
#include <array>
#include <mutex>

namespace ifscape {
class Sound final : public Audio {
public:
    explicit Sound(Assets& assets);
    ~Sound() override;
    Sound(const Sound&) = delete;
    Sound& operator=(const Sound&) = delete;
    void preload(const std::string& file);
    void play(const std::string& file,float volume=1,float pan=0) override;
    void spatial(const std::string& file,Vec3 source,Vec3 listener,float volume=1,float range=18) override;
    void music(const std::string& file,float volume=.5f,bool loop=true) override;
    void stopMusic() override;
    void volume(float master) override;
    bool activate(bool silentMonitor=false);
    Json stats() const;
    void mix(float* stereo,size_t frames);
    static constexpr int rate = 48000;
private:
    struct Device;
    struct Clip { std::vector<float> pcm; };
    struct Voice {
        const Clip* clip{};
        size_t cursor{};
        float left{}, right{};
        bool loop{};
    };
    Assets& assets_;
    std::map<std::string,Clip> clips_;
    std::unique_ptr<Device> output_;
    std::array<Voice,32> effects_{};
    Voice music_{};
    std::string song_;
    float master_ = 1;
    size_t next_ = 0, decodedBytes_ = 0;
    uint64_t requests_ = 0;
    uint64_t mixedFrames_ = 0;
    float peak_ = 0;
    bool silentMonitor_ = false;
    mutable std::mutex lock_;
};
} // namespace ifscape
