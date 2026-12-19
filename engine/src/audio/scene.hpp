#pragma once
#include "audio.hpp"

namespace ifscape::audio {
// Simulation state only. No callbacks read a World, a physics body or a
// transient entity pointer. Each session owns its own room and slot leases.
class AcousticScene {
public:
    void step(Context& c,Sound& sound,bool startup=false);
    Json inspect(const Context& c,const Sound& sound) const;
    bool used() const { return used_; }

private:
    static constexpr unsigned slots=Sound::sceneSlots;
    static constexpr unsigned loadLimit=2;
    static constexpr size_t byteLimit=48*1024*1024;
    struct Channel {
        std::string id,ignore;
        Emitter3D emitter;
        uint64_t instance{},nextRay{};
        Vec3 point{};
        float gain{},pan{},distance{},blocked{};
        bool sampled{},changed{};
    };
    struct Weight {
        std::string id;
        float weight{};
        int priority{};
    };
    std::array<Channel,slots> channels_{};
    std::vector<Weight> weights_;
    std::map<std::string,uint64_t> retry_;
    std::string dominant_,lastError_;
    Reverb room_{};
    float dry_=1,level_=1;
    unsigned cursor_{},queries_{},rays_{},inRange_{},overBudget_{},failures_{};
    unsigned loads_{},deferred_{};
    uint64_t scanned_{};
    bool used_{},running_{};
    void room(const World&,Sound&);
    void select(Context&,Sound&);
    void failed(Context&,const std::string& file,const std::exception&);
};
} // namespace ifscape::audio
