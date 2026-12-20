#include "texture_stream.hpp"
#include "native_device.hpp"
#include <algorithm>
#include <limits>
#include <stdexcept>

namespace ifscape::render {
#ifndef __EMSCRIPTEN__
namespace {
constexpr size_t perFrame = 1024 * 1024;
}
void TextureStream::plan(const std::vector<Key>& requested, size_t limit) {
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
            if (media.ticket == item.ticket && item.texture.bytes <= budget_ - bytes_) {
                bytes_ += item.texture.bytes;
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

bool TextureStream::begin(Upload& out, const Key& key, WarmMedia media, bool pixelArt) {
    out.ticket = media.ticket;
    auto& texture = out.texture;
    if (media.image->rgba) {
        const auto& pixels = *media.image;
        texture.width = pixels.width;
        texture.height = pixels.height;
        texture.nearest = pixelArt && !key.second && key.first.starts_with("assets/");
        texture.bytes = pixels.bytes() + (texture.nearest ? 0 : pixels.bytes() / 3);
        if (texture.bytes > budget_ - bytes_ || texture.width > device().textureSize ||
            texture.height > device().textureSize)
            return false;
        texture.bind();
        int count = 1;
        if (!texture.nearest)
            for (int n = std::max(texture.width, texture.height); n > 1; n /= 2)
                ++count;
        if (device().storage2D)
            device().storage2D(GL_TEXTURE_2D, count, GL_RGBA8, texture.width, texture.height);
        else
            for (int i = 0; i < count; ++i)
                glTexImage2D(GL_TEXTURE_2D, i, GL_RGBA8, std::max(1, texture.width >> i),
                             std::max(1, texture.height >> i), 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
        texture.filters(key.second, !texture.nearest);
    } else {
#ifndef IFSCAPE_DEV
        if (!device().storage2D || !key.first.ends_with(".dds"))
            return false;
        out.levels = bc7::layout(*media.data);
        texture.width = out.levels.front().width;
        texture.height = out.levels.front().height;
        texture.bytes = media.data->size() - bc7::header;
        if (texture.bytes > budget_ - bytes_)
            return false;
        texture.bind();
        device().storage2D(GL_TEXTURE_2D, GLsizei(out.levels.size()), bc7::format, texture.width, texture.height);
        texture.filters(true, true);
#else
        return false;
#endif
    }
    checkGL("stream storage");
    return true;
}

void TextureStream::advance(Upload& out, WarmMedia media, size_t allowance) {
    auto& t = out.texture;
    t.bind();
    if (out.levels.empty()) {
        const size_t pitch = size_t(t.width) * 4;
        const int rows = int(std::min<size_t>(t.height - out.row, allowance / pitch));
        glTexSubImage2D(GL_TEXTURE_2D, 0, 0, out.row, t.width, rows, GL_RGBA, GL_UNSIGNED_BYTE,
                        media.image->rgba.get() + out.row * pitch);
        out.row += rows;
        total_ += rows * pitch;
        if (out.row == t.height) {
            if (!t.nearest)
                glGenerateMipmap(GL_TEXTURE_2D);
            out.ready = true;
        }
    } else {
        // BC7 permits a partial four-row block only on the last edge.
        while (out.level < out.levels.size()) {
            const auto& level = out.levels[out.level];
            const size_t pitch = size_t((level.width + 3) / 4) * 16;
            const size_t blocks = std::min<size_t>((level.height - out.row + 3) / 4, allowance / pitch);
            if (!blocks)
                break;
            const int rows = std::min(level.height - out.row, int(blocks * 4));
            const size_t bytes = blocks * pitch;
            glCompressedTexSubImage2D(GL_TEXTURE_2D, GLint(out.level), 0, out.row, level.width, rows, bc7::format,
                                      GLsizei(bytes), media.data->data() + level.offset + out.row / 4 * pitch);
            out.row += rows;
            allowance -= bytes;
            total_ += bytes;
            if (out.row == level.height) {
                ++out.level;
                out.row = 0;
            }
        }
        out.ready = out.level == out.levels.size();
    }
    checkGL("stream upload");
}

bool TextureStream::pump(bool pixelArt) {
    // Skip a bounded number of retired/over-budget entries. An idle
    // stream performs no queries, allocations, GL work or mutex locking.
    for (int checked = 0; checked < 8 && !pending_.empty(); ++checked) {
        const auto& key = pending_.front();
        const auto media = store_.warmMedia(key.first);
        if (media.ticket && !media.data)
            break;
        auto it = staging_.find(key);
        if (!media.ticket || (!media.image->rgba && !key.first.ends_with(".dds"))) {
            if (it != staging_.end()) {
                bytes_ -= it->second.texture.bytes;
                staging_.erase(it);
                ++retired_;
            }
            pending_.pop_front();
            continue;
        }
        checkGL("before stream upload");
        try {
            if (it == staging_.end()) {
                Upload next;
                if (!begin(next, key, media, pixelArt)) {
                    ++skipped_;
                    pending_.pop_front();
                    continue;
                }
                it = staging_.emplace(key, std::move(next)).first;
                bytes_ += it->second.texture.bytes;
                peak_ = std::max(peak_, bytes_);
            }
            advance(it->second, media, perFrame);
            ++frames_;
            if (it->second.ready) {
                ++finished_;
                pending_.pop_front();
            }
            return true;
        } catch (const std::runtime_error&) {
            if (it != staging_.end()) {
                bytes_ -= it->second.texture.bytes;
                staging_.erase(it);
            }
            ++failed_;
            pending_.pop_front();
            return true;
        }
    }
    return false;
}

std::optional<TextureStream::Upload> TextureStream::claim(const std::string& name, bool repeat) {
    if (staging_.empty())
        return {};
    auto node = staging_.extract({name, repeat});
    if (!node) {
        if (auto other = staging_.extract({name, !repeat})) {
            bytes_ -= other.mapped().texture.bytes;
            ++retired_;
        }
        return {};
    }
    auto& item = node.mapped();
    bytes_ -= item.texture.bytes;
    const auto media = store_.warmMedia(name);
    if (item.ticket != media.ticket || !media.data) {
        ++retired_;
        return {};
    }
    if (item.ready)
        ++hits_;
    else {
        advance(item, media, std::numeric_limits<size_t>::max());
        ++partial_;
    }
    store_.finishUpload(name, item.ticket, !item.levels.empty());
    return std::move(item);
}
Json TextureStream::stats() const {
    return {{"budgetBytes", budget_},    {"bytes", bytes_},
            {"peakBytes", peak_},        {"perFrameBytes", perFrame},
            {"staged", staging_.size()}, {"pending", pending_.size()},
            {"uploadedBytes", total_},   {"frames", frames_},
            {"finished", finished_},     {"hits", hits_},
            {"partial", partial_},       {"retired", retired_},
            {"skipped", skipped_},       {"failed", failed_}};
}
#endif
void Textures::prefetch(const std::vector<MediaHint>& hints, size_t limit) {
#ifndef __EMSCRIPTEN__
    std::vector<std::string> files;
    std::vector<TextureStream::Key> images;
    for (const auto& hint : hints) {
        auto path = warmPath(hint);
        if (path.empty() || assets_.cached(path))
            continue;
        const auto ext = assetExtension(path);
        if (ext == ".png" || ext == ".jpg" || ext == ".jpeg" || ext == ".dds")
            images.emplace_back(path, hint.repeat);
        files.push_back(std::move(path));
    }
    assets_.prepareMedia(files, limit);
    if (!stream_ && !images.empty())
        stream_ = std::make_unique<TextureStream>(assets_);
    if (stream_)
        stream_->plan(images, limit);
#else
    (void)hints;
    (void)limit;
#endif
}
bool Textures::pump() {
#ifndef __EMSCRIPTEN__
    return stream_ && stream_->pump(pixelArt);
#else
    return false;
#endif
}
void Textures::describeStream(Json& result) const {
#ifndef __EMSCRIPTEN__
    if (stream_)
        result["stream"] = stream_->stats();
#else
    (void)result;
#endif
}
} // namespace ifscape::render
