#pragma once
#include "bc7.hpp"
#include <algorithm>
#include <bit>
#include <deque>
#include <limits>
#include <stdexcept>

namespace ifscape::render {
// The render thread owns all destination images. Only claim() exposes a
// texture to a draw, once all rows and mipmaps of the same ticket exist.
// The worker owns the source pixels throughout speculative copies.
template <class Storage, class Geometry = std::nullptr_t> class ImageStream {
  public:
    using Key = std::pair<std::string, bool>;
    struct Upload {
        Storage texture;
        Geometry geometry{};
        uint64_t ticket{};
        size_t bytes{};
        int width{}, height{}, mipCount{};
        bool nearest{}, ready{};
        std::vector<bc7::Level> levels; // Empty for RGBA, mipmaps generated on GPU.
        size_t level{};
        int row{};
    };

    explicit ImageStream(Assets& store) : store_(store) {}
    virtual ~ImageStream() = default;
    template <class Resolve>
    void plan(const std::vector<MediaHint>& hints, size_t limit, Resolve&& resolve, PrepareGeometry decode = {}) {
        std::vector<std::string> files;
        std::vector<Key> requested;
        for (const auto& hint : hints) {
            auto path = resolve(hint);
            if (path.empty() || (store_.cached(path) && !store_.warmMedia(path).model))
                continue;
            const auto ext = assetExtension(path);
            if (ext == ".png" || ext == ".jpg" || ext == ".jpeg" || ext == ".dds" || (decode && ext == ".glb"))
                requested.emplace_back(path, hint.repeat);
            files.push_back(std::move(path));
        }
        store_.prepareMedia(files, limit, std::move(decode));
        budget_ = limit;
        pending_.clear();
        // A prepared file is consumed once. A second sampler can use the
        // shared source in the regular asset cache after the first upload.
        std::set<std::string_view> seen;
        std::map<Key, Upload> keep;
        bytes_ = 0;
        for (const auto& key : requested) {
            if (!seen.insert(key.first).second)
                continue;
            if (auto node = staging_.extract(key)) {
                auto& item = node.mapped();
                const auto media = store_.warmMedia(key.first);
                if (media.ticket == item.ticket && item.bytes <= budget_ - bytes_) {
                    bytes_ += item.bytes;
                    const bool ready = item.ready;
                    keep.insert(std::move(node));
                    if (ready)
                        continue;
                } else
                    ++retired_;
            }
            pending_.push_back(key);
        }
        retired_ += staging_.size();
        staging_.swap(keep);
    }

    bool pump(bool pixelArt) {
        // Skip a bounded number of retired/over-budget entries. An idle
        // stream performs no queries, allocations, graphics work or mutex locking.
        for (int checked = 0; checked < 8 && !pending_.empty(); ++checked) {
            const auto& key = pending_.front();
            const auto media = store_.warmMedia(key.first);
            if (media.ticket && !media.data)
                break;
            auto it = staging_.find(key);
            if (!media.ticket || (!media.model && !media.image->rgba && !key.first.ends_with(".dds"))) {
                if (it != staging_.end()) {
                    bytes_ -= it->second.bytes;
                    staging_.erase(it);
                    ++retired_;
                }
                pending_.pop_front();
                continue;
            }
            before();
            try {
                if (it == staging_.end()) {
                    Upload next;
                    if (!begin(next, key, media, pixelArt)) {
                        ++skipped_;
                        pending_.pop_front();
                        continue;
                    }
                    it = staging_.emplace(key, std::move(next)).first;
                    bytes_ += it->second.bytes;
                    peak_ = std::max(peak_, bytes_);
                }
                advance(it->second, media, perFrame);
                ++frames_;
                if (it->second.ready) {
                    ++finished_;
                    pending_.pop_front();
                }
                return true;
            } catch (const std::runtime_error& error) {
                if (error_.empty())
                    error_ = key.first + ": " + error.what();
                if (it != staging_.end()) {
                    bytes_ -= it->second.bytes;
                    staging_.erase(it);
                }
                ++failed_;
                pending_.pop_front();
                return true;
            }
        }
        return false;
    }

    std::optional<Upload> claim(const std::string& name, bool repeat, bool model = false) {
        if (staging_.empty() && !model)
            return {};
        auto node = staging_.extract({name, repeat});
        std::optional<Upload> immediate;
        if (!node) {
            if (auto other = staging_.extract({name, !repeat})) {
                bytes_ -= other.mapped().bytes;
                ++retired_;
            }
            if (!model)
                return {};
            // Short approach: the worker may already have all data while
            // the GPU is still receiving an earlier file. The model is
            // now in use and no longer charged to speculative residency.
            const auto media = store_.warmMedia(name);
            if (!media.model ||
                !allocateGeometry(immediate.emplace(), *media.model, std::numeric_limits<size_t>::max()))
                return {};
            immediate->ticket = media.ticket;
        } else {
            bytes_ -= node.mapped().bytes;
        }
        auto& item = node ? node.mapped() : *immediate;
        const auto media = store_.warmMedia(name);
        if (item.ticket != media.ticket || !media.data) {
            ++retired_;
            return {};
        }
        if (item.ready)
            ++hits_;
        else {
            advance(item, media, std::numeric_limits<size_t>::max());
            if (immediate)
                ++decoded_;
            else
                ++partial_;
        }
        if (media.model) {
            publish(item, *media.model);
            ++models_;
        }
        store_.finishUpload(name, item.ticket, !item.levels.empty());
        return std::move(item);
    }
    Json stats() const {
        Json info = {{"budgetBytes", budget_},    {"bytes", bytes_},
                     {"peakBytes", peak_},        {"perFrameBytes", perFrame},
                     {"staged", staging_.size()}, {"pending", pending_.size()},
                     {"uploadedBytes", total_},   {"frames", frames_},
                     {"finished", finished_},     {"hits", hits_},
                     {"partial", partial_},       {"retired", retired_},
                     {"skipped", skipped_},       {"failed", failed_},
                     {"models", models_},         {"decodedOnly", decoded_}};
        if (!error_.empty())
            info["error"] = error_;
        return info;
    }

  private:
    virtual void before() {}
    virtual bool allocate(Upload&, bool repeat) = 0;
    virtual void copy(Upload&, int width, int rows, const uint8_t*, size_t bytes) = 0;
    virtual void complete(Upload&) = 0;
    virtual bool allocateGeometry(Upload&, const MeshPacket&, size_t) { return false; }
    virtual void transferGeometry(Upload&, const MeshPacket&, size_t) {}
    virtual void publish(Upload&, MeshPacket&) {}
    static constexpr size_t perFrame = 1024 * 1024;
    std::string error_;
    Assets& store_;
    std::deque<Key> pending_;
    std::map<Key, Upload> staging_;
    size_t budget_{}, bytes_{}, peak_{};
    uint64_t total_{}, frames_{}, finished_{}, hits_{}, partial_{}, retired_{}, skipped_{}, failed_{};
    uint64_t models_{}, decoded_{};

    bool begin(Upload& out, const Key& key, WarmMedia media, bool pixelArt) {
        out.ticket = media.ticket;
        if (media.model)
            return allocateGeometry(out, *media.model, budget_ - bytes_);
        if (media.image->rgba) {
            out.width = media.image->width;
            out.height = media.image->height;
            out.nearest = pixelArt && !key.second && key.first.starts_with("assets/");
            out.mipCount = out.nearest ? 1 : int(std::bit_width(unsigned(std::max(out.width, out.height))));
            // Non-square and odd mip chains need their actual footprint.
            for (int m = 0; m < out.mipCount; ++m)
                out.bytes += size_t(std::max(1, out.width >> m)) * std::max(1, out.height >> m) * 4;
        } else {
#ifndef IFSCAPE_DEV
            out.levels = bc7::layout(*media.data);
            out.width = out.levels.front().width;
            out.height = out.levels.front().height;
            out.bytes = media.data->size() - bc7::header;
            out.mipCount = int(out.levels.size());
#else
            return false;
#endif
        }
        return out.bytes <= budget_ - bytes_ && allocate(out, key.second);
    }

    void advance(Upload& out, WarmMedia media, size_t allowance) {
        if (media.model)
            return transferGeometry(out, *media.model, allowance);
        uploadRows(out, out.levels.empty() ? media.image->rgba.get() : media.data->data(), allowance);
    }

  protected:
    void transferred(size_t bytes) { total_ += bytes; }
    void uploadRows(Upload& out, const uint8_t* source, size_t& allowance) {
        const bool compressed = !out.levels.empty();
        const int block = compressed ? 4 : 1;
        // Copy whole compression blocks, clamping the last one at each
        // edge. RGBA has one source level and produces its mips on completion.
        while (out.level < (compressed ? out.levels.size() : 1)) {
            const auto level = compressed ? out.levels[out.level] : bc7::Level{out.width, out.height, 0, 0};
            const size_t pitch = compressed ? size_t((level.width + 3) / 4) * 16 : size_t(level.width) * 4;
            const size_t blocks = std::min<size_t>((level.height - out.row + block - 1) / block, allowance / pitch);
            if (!blocks)
                return;
            const int rows = std::min(level.height - out.row, int(blocks) * block);
            const size_t bytes = blocks * pitch;
            copy(out, level.width, rows, source + level.offset + out.row / block * pitch, bytes);
            out.row += rows;
            allowance -= bytes;
            total_ += bytes;
            if (out.row == level.height) {
                ++out.level;
                out.row = 0;
            }
        }
        complete(out);
        out.ready = true;
    }
};
} // namespace ifscape::render
