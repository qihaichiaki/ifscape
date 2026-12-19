#pragma once
#include <ifscape/ifscape.hpp>

namespace ifscape {

// A standalone virtual controller. No game commands are interpreted and
// hardware input stays available for pause, skip and player takeover.
class InputTrack {
public:
    // Accepts an array or a recording with a "steps" array. One tap lasts
    // two ticks. Edges are applied immediately before the next simulated tick.
    explicit InputTrack(const Json& recording);
    // Seek within the input only. It does not rewind or advance the world.
    void seek(uint32_t frame);
    bool step(); // false after the final tick, with a neutral controller
    const Input& input() const { return input_; }
    uint32_t frame() const { return frame_; }
    uint32_t duration() const { return duration_; }
    size_t size() const { return count_; }
    Json snapshot() const;
private:
    struct Change { uint32_t frame; Json event; };
    std::vector<Change> changes_;
    Input input_;
    uint32_t duration_=0,frame_=0;
    size_t count_=0,index_=0;
    bool ended_=false;
};

} // namespace ifscape
