#include "prefetch.hpp"
#ifndef __EMSCRIPTEN__
#include <stb_image.h>
#include <algorithm>
#include <stdexcept>
#include <utility>

namespace ifscape {
MediaPrefetch::MediaPrefetch(Paths paths, PrepareGeometry decoder)
    : paths_(std::move(paths)), decoder_(std::move(decoder)), worker_([this] { process(); }) {
}
MediaPrefetch::~MediaPrefetch() {
    {
        std::lock_guard lock(mutex_);
        done_ = true;
    }
    signal_.notify_one();
    worker_.join();
}
void MediaPrefetch::plan(const std::vector<std::string>& names, size_t budget, const Assets& assets) {
    std::map<std::string, Job> next;
    std::unique_lock lock(mutex_);
    queue_.clear();
    budget_ = budget;
    resident_ = 0;
    for (const auto& name : names) {
        auto [slot, fresh] = next.try_emplace(name);
        if (!fresh)
            continue;
        auto& job = slot->second;
        auto prior = jobs_.find(name);
        if (prior != jobs_.end() && prior->second.state != State::Skipped &&
            prior->second.sourceTaken == assets.cached(name) && prior->second.payload.bytes() <= budget_ - resident_) {
            job = std::move(prior->second);
            resident_ += job.payload.bytes();
        } else
            job.ticket = ++ticket_;
        if (job.state == State::Queued)
            queue_.push_back(name);
    }
    next.swap(jobs_);
    for (auto& [name, job] : next) {
        if (size_t n = job.payload.bytes()) {
            retiring_ += n;
            drops_.push_back(std::move(job.payload));
        }
    }
    lock.unlock();
    signal_.notify_one();
}
WarmMedia MediaPrefetch::peek(const std::string& name, bool cached) const {
    std::lock_guard lock(mutex_);
    auto it = jobs_.find(name);
    if (it == jobs_.end() || it->second.state == State::Skipped || cached != it->second.sourceTaken)
        return {};
    const auto& job = it->second;
    if (job.state != State::Ready)
        return {job.ticket};
    return {job.ticket, &job.payload.data, &job.payload.image, job.payload.geometry.model.get(),
            job.payload.geometry.rig};
}
void MediaPrefetch::finishUpload(const std::string& name, uint64_t ticket, bool transient) {
    // Releasing large decoder buffers on the game thread can itself be
    // an arrival spike. Keep them charged until the worker releases them.
    std::unique_lock lock(mutex_);
    auto found = jobs_.find(name);
    if (found == jobs_.end() || found->second.ticket != ticket || found->second.state != State::Ready)
        throw std::logic_error("unmatched texture prefetch");
    auto& value = found->second.payload;
    auto& drop = drops_.emplace_back();
    if (transient) {
        drop = std::move(value);
        jobs_.erase(found);
        ++hits_;
    } else if (value.geometry.model) {
        drop.geometry = std::exchange(value.geometry, {});
        ++modelsUsed_;
        if (found->second.sourceTaken)
            jobs_.erase(found);
    } else {
        drop.image = std::move(value.image);
        ++pixelsUsed_;
    }
    resident_ -= drop.bytes();
    retiring_ += drop.bytes();
    lock.unlock();
    signal_.notify_one();
}
Bytes MediaPrefetch::take(const std::string& name, ImagePixels* image) {
    std::unique_lock lock(mutex_);
    auto found = jobs_.find(name);
    if (found == jobs_.end())
        return {};
    // Collision or a socket can need the source before the first draw.
    // Leave the decoded packet and its upload ticket attached to this
    // cache entry until render claims it or the cell retires it.
    auto& staged = found->second;
    if (staged.payload.geometry.model && !staged.sourceTaken) {
        staged.sourceTaken = true;
        resident_ -= staged.payload.data.size();
        ++hits_;
        return std::exchange(staged.payload.data, {});
    }
    auto job = std::move(found->second);
    jobs_.erase(found);
    if (job.state != State::Ready) {
        ++misses_;
        return {};
    }
    if (!job.sourceTaken)
        ++hits_;
    resident_ -= job.payload.bytes();
    if (image && job.payload.image.rgba) {
        ++pixelsUsed_;
        *image = std::move(job.payload.image);
    }
    if (job.payload.geometry.model) {
        retiring_ += job.payload.geometry.bytes;
        drops_.emplace_back().geometry = std::move(job.payload.geometry);
        signal_.notify_one();
    }
    lock.unlock();
    return std::move(job.payload.data);
}

MediaPrefetch::Payload MediaPrefetch::read(const std::string& name, size_t limit) const {
    Payload result;
    const auto file = paths_.resolve(name);
    if (fs::file_size(file) > std::min(limit, maxAssetBytes))
        return result;
    result.data = readBytes(file, limit);
    auto ext = assetExtension(name);
    if (ext == ".glb" && decoder_) {
        result.geometry = decoder_(paths_, name, result.data, limit - result.data.size());
        return result;
    }
    if (ext != ".png" && ext != ".jpg" && ext != ".jpeg")
        return result;
    int w{}, h{}, channels{};
    auto size = static_cast<int>(result.data.size());
    if (!stbi_info_from_memory(result.data.data(), size, &w, &h, &channels) || w <= 0 || h <= 0 ||
        uint64_t(w) * h * 4 > limit - result.data.size())
        return result;
    // Only decode when both representations fit the retained payload budget.
    // Metadata and the decoder's internal temporary working space are extra.
    auto* data = stbi_load_from_memory(result.data.data(), size, &w, &h, &channels, 4);
    if (data)
        result.image = {{data, stbi_image_free}, w, h};
    return result;
}

void MediaPrefetch::process() {
    std::unique_lock lock(mutex_);
    for (;;) {
        signal_.wait(lock, [&] { return done_ || !drops_.empty() || !queue_.empty(); });
        if (done_)
            return;
        if (!drops_.empty()) {
            std::vector<Payload> drops;
            drops.swap(drops_);
            const auto bytes = retiring_;
            lock.unlock();
            drops.clear();
            lock.lock();
            retiring_ -= bytes;
            continue;
        }
        auto name = std::move(queue_.front());
        queue_.pop_front();
        auto found = jobs_.find(name);
        if (found == jobs_.end() || found->second.state != State::Queued)
            continue;
        const auto ticket = found->second.ticket;
        const size_t left = budget_ - resident_;
        found->second.state = State::Reading;
        lock.unlock();
        Payload value;
        bool failed = false;
        try {
            value = read(name, left);
        } catch (const std::exception&) {
            failed = true;
        }
        lock.lock();
        ++reads_;
        auto current = jobs_.find(name);
        if (current == jobs_.end() || current->second.ticket != ticket) {
            ++stale_;
            lock.unlock();
            value = {};
            lock.lock();
            continue;
        }
        auto& job = current->second;
        if (failed || value.data.empty() || value.bytes() > budget_ - resident_) {
            job.state = State::Skipped;
            if (failed)
                ++failed_;
            else
                ++skipped_;
            lock.unlock();
            value = {};
            lock.lock();
        } else {
            resident_ += value.bytes();
            peak_ = std::max(peak_, resident_ + retiring_);
            if (value.image.rgba)
                ++decoded_;
            if (value.geometry.model)
                ++models_;
            job.payload = std::move(value);
            job.state = State::Ready;
        }
    }
}
Json MediaPrefetch::stats() const {
    std::lock_guard lock(mutex_);
    size_t ready = 0, pending = 0;
    for (const auto& [name, job] : jobs_) {
        if (job.state == State::Ready)
            ++ready;
        else if (job.state == State::Queued || job.state == State::Reading)
            ++pending;
    }
    return {{"budgetBytes", budget_},
            {"bytes", resident_},
            {"peakBytes", peak_},
            {"ready", ready},
            {"pending", pending},
            {"reads", reads_},
            {"hits", hits_},
            {"misses", misses_},
            {"failed", failed_},
            {"overBudget", skipped_},
            {"decoded", decoded_},
            {"pixelsUsed", pixelsUsed_},
            {"stale", stale_},
            {"models", models_},
            {"modelsUsed", modelsUsed_},
            {"retiringBytes", retiring_}};
}
} // namespace ifscape
#endif
