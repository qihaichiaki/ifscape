#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>

namespace ifscape {
class FixedClock {
public:
    static constexpr double period = 1.0 / 60.0;
    static constexpr int maxSteps = 8;
    template<class Fn> int advance(double elapsed, Fn&& tick) {
        return advance(elapsed, tick, [] {});
    }
    // A replay can end partway through a batch. Sample only the boundary
    // before the last step that will actually run, never a single-step frame.
    template<class Fn, class Sample>
    int advance(double elapsed, Fn&& tick, Sample&& beforeLast, int64_t limit = maxSteps) {
        if (!std::isfinite(elapsed) || elapsed<0) return 0;
        residual_ += std::min(elapsed,1.0);
        const int due = int((residual_ + 1e-12) / period);
        const int budget = std::min(due,maxSteps);
        dropped_ += due-budget;
        residual_ = std::max(0.0,residual_-due*period);
        const int count = int(std::clamp<int64_t>(limit, 0, budget));
        for (int i=0; i<count; ++i) {
            tick();
            if (i+2 == count) beforeLast();
        }
        return count;
    }
    uint64_t dropped() const { return dropped_; }
    double fraction() const { return residual_ / period; }
    void reset() { residual_ = 0; dropped_ = 0; }
private:
    double residual_ = 0;
    uint64_t dropped_ = 0;
};
} // namespace ifscape
