#pragma once

#include "assets/assets.hpp"
#include <exception>
#ifndef __EMSCRIPTEN__
#include <condition_variable>
#include <deque>
#include <mutex>
#include <thread>
#endif

namespace ifscape::scene {
// Only immutable scene documents are touched on the worker. Media stores,
// scripting, physics and OpenGL stay confined to the game thread.
class CellLibrary {
  public:
    explicit CellLibrary(Paths paths);
    ~CellLibrary();
    CellLibrary(const CellLibrary&) = delete;
    CellLibrary& operator=(const CellLibrary&) = delete;
    void request(const std::vector<std::string>& ordered);
    const World& acquire(const std::string& file);
    Json stats() const;
#ifdef IFSCAPE_DEV
    // Immutable preview sources never enter the streamer's request queue or counters.
    struct Preview {
        World world;
        size_t bytes{};
        std::map<std::string, uintmax_t> media;
    };
    std::shared_ptr<const Preview> preview(const std::string& file, size_t& budget) const;
#endif
#ifndef __EMSCRIPTEN__
    bool hints(uint64_t& revision, const std::vector<std::string>& order, std::vector<MediaHint>& output) const;
#endif

  private:
    struct Blueprint {
        World world;
        std::map<std::string, size_t> documents;
        std::exception_ptr error;
        std::vector<MediaHint> hints;
    };
    Paths paths_;
    std::map<std::string, std::shared_ptr<const Blueprint>> files_;
    std::shared_ptr<const Blueprint> load(const std::string& file) const;
    uint64_t reads_{}, waits_{};
    double waitMs_{};
#ifndef __EMSCRIPTEN__
    mutable std::mutex mutex_;
    std::condition_variable signal_;
    std::deque<std::string> queue_;
    std::string loading_;
    bool stopping_{};
    uint64_t revision_{1};
    std::thread worker_;
    void process();
#endif
};
} // namespace ifscape::scene
