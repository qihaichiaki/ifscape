#pragma once
#include "gl.hpp"
#include <chrono>
#include <stdexcept>

namespace ifscape::render {
// This timer is enabled only for a requested benchmark. The normal game
// never starts a query and never synchronizes for profiling.
class FrameTimer {
#if !defined(__EMSCRIPTEN__) && !defined(IFSCAPE_RELEASE)
    using Clock = std::chrono::steady_clock;
    static constexpr size_t capacity = std::tuple_size_v<decltype(FrameSample::phases)> + 1;
    std::vector<Object<Kind::Query>> queries_;
    std::array<Clock::time_point, capacity> cpu_{};
    std::array<const char*, capacity> labels_{};
    size_t count_{};
    int bits_ = -1;
    static double ms(Clock::time_point end, Clock::time_point start) {
        return std::chrono::duration<double, std::milli>(end - start).count();
    }
    GLuint64 read(size_t index) const {
        GLuint64 stamp{};
        glGetQueryObjectui64v(queries_[index].id(), GL_QUERY_RESULT, &stamp);
        return stamp;
    }

  public:
    void begin(bool enabled) {
        count_ = 0;
        if (!enabled)
            return;
        if (bits_ < 0) {
            glGetQueryiv(GL_TIMESTAMP, GL_QUERY_COUNTER_BITS, &bits_);
            if (bits_ > 0)
                queries_.resize(capacity);
        }
        cpu_[0] = Clock::now();
        if (bits_)
            glQueryCounter(queries_[0].id(), GL_TIMESTAMP);
        count_ = 1;
    }
    void mark(const char* label) {
        if (!count_)
            return;
        if (count_ == capacity)
            throw std::logic_error("too many render phases");
        if (bits_)
            glQueryCounter(queries_[count_].id(), GL_TIMESTAMP);
        cpu_[count_] = Clock::now();
        labels_[count_++] = label;
    }
    void finish(FrameSample& sample) {
        // One synchronization per measured frame like an ordinary rendered
        // benchmark. Read all stamps after the frame instead of per draw.
        glFinish();
        const auto done = Clock::now();
        sample.waitMs = ms(done, cpu_[count_ - 1]);
        sample.gpuValid = bits_ > 0;
        sample.timestampBits = bits_;
        sample.count = count_ - 1;
        GLuint64 previous = bits_ ? read(0) : 0;
        const GLuint64 mask = bits_ >= 64 ? ~GLuint64(0) : (GLuint64(1) << bits_) - 1;
        if (bits_ > 0 && bits_ < 64 && ms(done, cpu_[0]) * 1.e6 >= double(mask))
            sample.gpuValid = false;
        for (size_t i = 1; i < count_; ++i) {
            const auto next = bits_ ? read(i) : 0;
            const double gpuMs = double((next - previous) & mask) * 1.e-6;
            sample.phases[i - 1] = {labels_[i], ms(cpu_[i], cpu_[i - 1]), gpuMs};
            previous = next;
        }
        sample.readbackMs = ms(Clock::now(), done);
        count_ = 0;
    }
#else
  public:
    void begin(bool) {}
    void mark(const char*) {}
    void finish(FrameSample&) { throw std::logic_error("native development timer required"); }
#endif
};
} // namespace ifscape::render
