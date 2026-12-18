#pragma once
#include "runtime/runtime.hpp"
#include "step_trace.hpp"

namespace ifscape {
struct PendingFrames {
    struct Entry {
        size_t index;
        std::function<Bytes()> encode;
    };
    std::vector<Entry> entries;
    uint64_t bytes=0;
    size_t synchronous=0;
};

// A private test-player run. One request owns the sandbox, trace and clock
// until completion. The host only supplies presentation times, never inputs.
class PacedReplay {
public:
    PacedReplay(Runtime& runtime,Json script,fs::path output);
    // Present one frame. Return false after the requested interval.
    bool frame(double elapsed);
    Json finish();

private:
    Runtime& runtime_;
    Json script_,report_;
    fs::path output_;
    std::unique_ptr<StepTrace> trace_;
    FixedClock clock_;
    PendingFrames frames_;
    struct Interval {
        double milliseconds;
        int64_t afterTick;
        double advanceMs, submitMs;
    };
    std::vector<Interval> intervals_;
    double advanceMs_=0, submitMs_=0, advanceTotal_=0, submitTotal_=0;
    uint64_t calls_=0;
    int maxCalls_=0;
    double prepareMs_=0;
    Json knownAssets_,loads_=Json::array(),audioStart_=Json::array();
    uint32_t generation_=0;
    bool observing_=false,loadsTruncated_=false;
    void trackLoads(const char* phase);
    size_t index_=0;
    int first_=0,last_=0,remaining_=0;
    int64_t tick_=0;
    int tap_=0;
    double elapsed_=0;
    size_t draws_=0,duplications_=0,skipped_=0;
    bool failed_=false;
    void consume(int64_t until);
    void fail(const std::exception& error);
};
} // namespace ifscape
