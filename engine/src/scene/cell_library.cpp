#include "cell_library.hpp"
#include "media.hpp"
#include "prefabs.hpp"
#include <chrono>
#include <stdexcept>

namespace ifscape::scene {
namespace {
World readCell(const std::string& file, const World::DocumentLoader& read) {
    auto document = read(file);
    if (document.contains("partition"))
        throw std::invalid_argument("nested partitions are not allowed");
    return World::fromJson(document, read);
}
} // namespace

CellLibrary::CellLibrary(Paths paths) : paths_(std::move(paths)) {
#ifndef __EMSCRIPTEN__
    worker_ = std::thread([this] { process(); });
#endif
}

CellLibrary::~CellLibrary() {
#ifndef __EMSCRIPTEN__
    {
        std::lock_guard lock(mutex_);
        stopping_ = true;
    }
    signal_.notify_all();
    worker_.join();
#endif
}

std::shared_ptr<const CellLibrary::Blueprint> CellLibrary::load(const std::string& file) const {
    auto result = std::make_shared<Blueprint>();
    try {
        const auto read = [&](const std::string& name) {
            auto data = readBytes(paths_.resolve(name, true));
            result->documents.emplace(name, data.size());
            return Json::parse(data.begin(), data.end());
        };
        result->world = readCell(file, read);
#ifndef __EMSCRIPTEN__
        std::set<std::pair<std::string, bool>> seen;
        mediaIn(result->world, [&](const std::string& path, bool repeat) {
            if (!assetPath(path) || !seen.emplace(path, repeat).second)
                return;
            const auto ext = assetExtension(path);
            if (ext == ".png" || ext == ".jpg" || ext == ".jpeg" || ext == ".glb" || ext == ".gltf" || ext == ".ibl" ||
                ext == ".instances")
                result->hints.push_back({path, repeat});
        });
#endif
    } catch (...) {
        // A broken file in the outer ring must never cancel an unrelated
        // transfer. Surface its error only when its cell becomes active.
        result->error = std::current_exception();
    }
    return result;
}

#ifdef IFSCAPE_DEV
std::shared_ptr<const CellLibrary::Preview> CellLibrary::preview(const std::string& file, size_t& budget) const {
    auto result = std::make_shared<Preview>();
    const auto start = budget;
    result->world = readCell(file, [&](const std::string& name) {
        const auto path = paths_.resolve(name, true);
        std::error_code issue;
        const auto size = fs::file_size(path, issue);
        if (issue)
            throw std::invalid_argument("preview document unavailable: " + name);
        if (size > budget)
            throw std::invalid_argument("preview exceeds 16 MiB of documents: " + name);
        auto data = readBytes(path, budget);
        budget -= data.size();
        return Json::parse(data.begin(), data.end());
    });
    result->bytes = start - budget;
    mediaIn(result->world, [&](const std::string& path, bool) {
        if (!assetPath(path) || result->media.contains(path))
            return;
        if (result->media.size() >= 256)
            throw std::invalid_argument("cell preview exceeds 256 media files");
        std::error_code issue;
        const auto size = fs::file_size(paths_.resolve(path, true), issue);
        if (issue)
            throw std::invalid_argument("preview asset unavailable: " + path);
        result->media.emplace(path, size);
    });
    return result;
}
#endif

void CellLibrary::request(const std::vector<std::string>& ordered) {
    std::map<std::string, std::shared_ptr<const Blueprint>> next;
#ifndef __EMSCRIPTEN__
    std::unique_lock lock(mutex_);
    queue_.clear();
#endif
    for (const auto& file : ordered) {
        auto [it, fresh] = next.try_emplace(file);
        if (!fresh)
            continue;
        if (auto found = files_.find(file); found != files_.end())
            it->second = found->second;
#ifndef __EMSCRIPTEN__
        if (!it->second && file != loading_)
            queue_.push_back(file);
#endif
    }
    next.swap(files_);
#ifndef __EMSCRIPTEN__
    ++revision_;
    lock.unlock();
    signal_.notify_all();
#endif
}

const World& CellLibrary::acquire(const std::string& file) {
    using Clock = std::chrono::steady_clock;
    auto start = Clock::now();
#ifndef __EMSCRIPTEN__
    std::unique_lock lock(mutex_);
#endif
    auto& slot = files_.at(file);
    if (!slot) {
        ++waits_;
#ifndef __EMSCRIPTEN__
        signal_.wait(lock, [&] { return bool(slot); });
#else
        slot = load(file);
        ++reads_;
#endif
        waitMs_ += std::chrono::duration<double, std::milli>(Clock::now() - start).count();
    }
    if (slot->error) {
        try {
            std::rethrow_exception(slot->error);
        } catch (const std::exception& e) {
            throw std::runtime_error(file + ": " + e.what());
        }
    }
    return slot->world;
}
#ifndef __EMSCRIPTEN__
bool CellLibrary::hints(uint64_t& revision, const std::vector<std::string>& order,
                        std::vector<MediaHint>& output) const {
    std::lock_guard lock(mutex_);
    if (revision_ == revision)
        return false;
    for (const auto& name : order) {
        auto it = files_.find(name);
        if (it == files_.end() || !it->second || it->second->error)
            continue;
        const auto& hints = it->second->hints;
        output.insert(output.end(), hints.begin(), hints.end());
    }
    revision = revision_;
    return true;
}
void CellLibrary::process() {
    std::unique_lock lock(mutex_);
    for (;;) {
        signal_.wait(lock, [&] { return stopping_ || !queue_.empty(); });
        if (stopping_)
            return;
        loading_ = std::move(queue_.front());
        queue_.pop_front();
        lock.unlock();
        auto result = load(loading_);
        lock.lock();
        ++reads_;
        if (auto found = files_.find(loading_); found != files_.end()) {
            found->second = std::move(result);
            ++revision_;
        }
        loading_.clear();
        signal_.notify_all();
    }
}
#endif

Json CellLibrary::stats() const {
#ifndef __EMSCRIPTEN__
    std::lock_guard lock(mutex_);
    constexpr bool threaded = true;
#else
    constexpr bool threaded = false;
#endif
    size_t entities = 0, ready = 0, errors = 0;
    std::map<std::string, size_t> documents;
    for (const auto& [file, entry] : files_)
        if (entry) {
            ++ready;
            if (entry->error)
                ++errors;
            entities += entry->world.entities().size();
            documents.insert(entry->documents.begin(), entry->documents.end());
        }
    return {{"threaded", threaded},  {"requested", files_.size()},
            {"ready", ready},        {"errors", errors},
            {"reads", reads_},       {"waits", waits_},
            {"waitMs", waitMs_},     {"templateEntities", entities},
            {"documents", documents}};
}
} // namespace ifscape::scene
