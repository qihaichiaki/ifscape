#pragma once
#ifndef __EMSCRIPTEN__
#include "assets.hpp"
#include <condition_variable>
#include <deque>
#include <mutex>
#include <thread>

namespace ifscape {
// One speculative lane, independent from scene parsing. No operation on the
// game thread waits for a speculative file read or decoder to finish.
class MediaPrefetch {
  public:
    explicit MediaPrefetch(Paths paths);
    ~MediaPrefetch();
    MediaPrefetch(const MediaPrefetch&) = delete;
    MediaPrefetch& operator=(const MediaPrefetch&) = delete;
    void plan(const std::vector<std::string>& names, size_t budget);
    WarmMedia peek(const std::string& name) const;
    void finishUpload(const std::string& name, uint64_t ticket, bool transient);
    Bytes take(const std::string& name, ImagePixels* image);
    Json stats() const;

  private:
    struct Payload {
        Bytes data;
        ImagePixels image;
        size_t bytes() const { return data.size() + image.bytes(); }
    };
    enum class State { Queued, Reading, Ready, Skipped };
    struct Job {
        uint64_t ticket{};
        State state{State::Queued};
        Payload payload;
    };
    Paths paths_;
    mutable std::mutex mutex_;
    std::condition_variable signal_;
    std::map<std::string, Job> jobs_;
    std::deque<std::string> queue_;
    std::vector<Payload> drops_;
    size_t retiring_{};
    size_t budget_{}, resident_{}, peak_{};
    uint64_t ticket_{}, reads_{}, hits_{}, misses_{}, failed_{}, skipped_{}, decoded_{}, pixelsUsed_{}, stale_{};
    bool done_{};
    std::thread worker_;
    Payload read(const std::string& name, size_t limit) const;
    void process();
};
} // namespace ifscape
#endif
