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
        if (!std::isfinite(elapsed) || elapsed<0) return 0;
        residual_ += std::min(elapsed,1.0);
        const int due = int((residual_ + 1e-12) / period);
        const int count = std::min(due,maxSteps);
        dropped_ += due-count;
        residual_ = std::max(0.0,residual_-due*period);
        for (int i=0; i<count; ++i) tick();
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
