#include "images.hpp"
#include "rendering/image_stream.hpp"
#include "pipeline.hpp"
#include "ReduceCS.dxil.hpp"
#include <stb_image.h>
#include <algorithm>
#include <bit>
#include <stdexcept>

namespace ifscape::render::dx12 {
struct Images::Stream final : ImageStream<Image> {
    explicit Stream(Images& owner) : ImageStream(owner.assets_), owner(owner) {}
    Images& owner;
    bool allocate(Upload& next, bool) override {
        next.texture = owner.allocate(next.width, next.height, next.mipCount, !next.levels.empty());
        return true;
    }
    void copy(Upload& next, int, int rows, const uint8_t* data, size_t bytes) override {
        // A camera cut can cancel the plan between two stripes. Keep the
        // destination and its heap slot alive through this submission.
        auto& device = owner.d_;
        device.retire(next.texture);
        device.copyImage(next.texture->data.Get(), unsigned(next.level), data, bytes, next.row, rows);
        next.texture->bytes += bytes;
    }
    void complete(Upload& next) override {
        auto& image = *next.texture;
        owner.d_.barrier(image.data.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead,
                         image.compressed ? D3D12_RESOURCE_BARRIER_ALL_SUBRESOURCES : 0);
        if (!image.compressed && image.levels > 1)
            owner.mips(image);
    }
};
Images::~Images() = default;
void Images::prefetch(const std::vector<MediaHint>& hints, size_t limit) {
    if (!stream_ && !hints.empty())
        stream_ = std::make_unique<Stream>(*this);
    if (stream_)
        stream_->plan(hints, limit, [&](const MediaHint& hint) -> std::string {
            if (names_.contains({hint.path, hint.repeat}))
                return {};
            if (hint.repeat)
                if (const auto* key = encoded(hint.path)) {
                    auto found = encoded_.find(*key);
                    if (found != encoded_.end() && !found->second.expired())
                        return {};
                    return std::string(bc7::folder) + *key + ".dds";
                }
            return hint.path;
        });
}
bool Images::pump() {
    return stream_ && stream_->pump(false);
}
Images::Images(Device& d, Assets& a) : d_(d), assets_(a), reduce_(compute(d, shader(dxil_ReduceCS))) {
    constexpr uint8_t white[]{255, 255, 255, 255};
    names_[{"", false}] = rgba(1, 1, white);
}
void Images::copy(Texture& image, unsigned level, const uint8_t* bytes, size_t size) {
    d_.copyImage(image.data.Get(), level, bytes, size);
    image.bytes += size;
}
void Images::mips(Texture& image) {
    // Restrict each SRV to the previous level. No shader can address the
    // subresource being written, including under GPU based validation.
    auto views = std::make_shared<std::vector<View>>();
    views->reserve(2 * (image.levels - 1));
    d_.cmd->SetPipelineState(reduce_.Get());
    for (int i = 1; i < image.levels; ++i) {
        auto& src = views->emplace_back(d_);
        auto& dst = views->emplace_back(d_);
        D3D12_SHADER_RESOURCE_VIEW_DESC input{};
        input.Format = ldrFormat;
        input.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        input.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
        input.Texture2D.MostDetailedMip = i - 1;
        input.Texture2D.MipLevels = 1;
        d_.gpu->CreateShaderResourceView(image.data.Get(), &input, src.cpu());
        D3D12_UNORDERED_ACCESS_VIEW_DESC output{};
        output.Format = ldrFormat;
        output.ViewDimension = D3D12_UAV_DIMENSION_TEXTURE2D;
        output.Texture2D.MipSlice = i;
        d_.gpu->CreateUnorderedAccessView(image.data.Get(), nullptr, &output, dst.cpu());
        d_.barrier(image.data.Get(), D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, i);
        const unsigned w = std::max(1, image.width >> i), h = std::max(1, image.height >> i);
        const unsigned args[]{src.id(), dst.id(), w, h};
        d_.cmd->SetComputeRoot32BitConstants(1, 4, args, 0);
        d_.cmd->Dispatch((w + 7) / 8, (h + 7) / 8, 1);
        d_.barrier(image.data.Get(), D3D12_RESOURCE_STATE_UNORDERED_ACCESS, shaderRead, i);
        image.bytes += size_t(w) * h * 4;
    }
    d_.retire(std::move(views));
}
Image Images::allocate(int w, int h, int count, bool compressed) {
    if (w <= 0 || h <= 0 || w > 16384 || h > 16384)
        throw std::runtime_error("invalid image dimensions");
    auto out = std::make_shared<Texture>(d_);
    out->width = w;
    out->height = h;
    out->levels = count;
    out->compressed = compressed;
    const auto flags = !compressed && count > 1 ? D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS : D3D12_RESOURCE_FLAG_NONE;
    out->data =
        d_.texture(compressed ? DXGI_FORMAT_BC7_UNORM : ldrFormat, w, h, D3D12_RESOURCE_STATE_COPY_DEST, flags, count);
    d_.gpu->CreateShaderResourceView(out->data.Get(), nullptr, out->view.cpu());
    return out;
}
Image Images::rgba(int w, int h, const uint8_t* raw) {
    if (!raw)
        throw std::runtime_error("empty RGBA image");
    auto out = allocate(w, h, int(std::bit_width(unsigned(std::max(w, h)))), false);
    copy(*out, 0, raw, size_t(w) * h * 4);
    d_.barrier(out->data.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead, 0);
    if (out->levels > 1)
        mips(*out);
    return out;
}
Image Images::decode(const std::string& key, std::span<const uint8_t> data, const ImagePixels& prepared) {
    if (prepared.rgba)
        return rgba(prepared.width, prepared.height, prepared.rgba.get());
    int w{}, h{}, n{};
    std::unique_ptr<uint8_t, decltype(&stbi_image_free)> pixels(
        stbi_load_from_memory(data.data(), int(data.size()), &w, &h, &n, 4), stbi_image_free);
    if (!pixels)
        throw std::runtime_error("texture " + key + ": " + stbi_failure_reason());
    return rgba(w, h, pixels.get());
}
const std::string* Images::encoded(const std::string& key) {
#ifndef IFSCAPE_DEV
    if (!index_)
        index_.emplace().load(assets_);
    return index_->lookup(key);
#else
    (void)key;
    return nullptr;
#endif
}
Image Images::bc7Image(const std::string& key) {
    const auto* hash = encoded(key);
    if (!hash)
        return {};
    if (auto known = encoded_[*hash].lock())
        return known;
    const auto file = std::string(bc7::folder) + *hash + ".dds";
    if (stream_) {
        if (auto claimed = stream_->claim(file, true)) {
            encoded_[*hash] = claimed->texture;
            return std::move(claimed->texture);
        }
    }
    Bytes data;
    std::vector<bc7::Level> levels;
    try {
        data = assets_.transient(file, 96 * 1024 * 1024);
        levels = bc7::layout(data);
    } catch (const std::runtime_error& e) {
        index_->failed.insert(*hash);
        if (index_->error.empty())
            index_->error = key + ": " + e.what();
        return {};
    }
    auto out = allocate(levels.front().width, levels.front().height, int(levels.size()), true);
    for (unsigned i = 0; i < levels.size(); ++i)
        copy(*out, i, data.data() + levels[i].offset, levels[i].size);
    d_.barrier(out->data.Get(), D3D12_RESOURCE_STATE_COPY_DEST, shaderRead);
    encoded_[*hash] = out;
    return out;
}
Image Images::load(const std::string& key, bool material, std::span<const uint8_t> bytes) {
    const Key name{key, material};
    if (auto it = names_.find(name); it != names_.end())
        return it->second;
    Image out;
    if (material && key.starts_with("assets/"))
        out = bc7Image(key);
    if (!out && bytes.data())
        out = decode(key, bytes);
    if (!out) {
        auto staged = stream_ ? stream_->claim(key, material) : std::nullopt;
        ImagePixels prepared;
        const auto source = assets_.source(key, maxAssetBytes, &prepared);
        auto& link = sources_[source.identity];
        out = link.lock();
        if (!out) {
            out = staged ? std::move(staged->texture) : decode(key, source.data, prepared);
            link = out;
        }
    }
    names_.emplace(name, out);
    return out;
}
Image Images::get(const std::string& key, bool material) {
    return load(key, material && !key.empty(), {});
}
QuadSheet Images::sheet(const std::string& key) {
    auto image = get(key);
    return {image->id(), image->width, image->height, pixelArt && key.starts_with("assets/")};
}
void Images::trim(const Assets::Names& keep) {
    std::erase_if(names_, [&](auto& pair) {
        const auto& path = pair.first.first;
        if (!path.starts_with("assets/") || keep.contains(path))
            return false;
        d_.retire(pair.second);
        return true;
    });
    std::erase_if(sources_, [](const auto& item) { return item.second.expired(); });
    std::erase_if(encoded_, [](const auto& item) { return item.second.expired(); });
}
void Images::stats(Json& result) const {
    if (stream_)
        result["stream"] = stream_->stats();
    std::set<const Texture*> unique;
    size_t bytes{}, saved{}, compressed{}, levels{}, blocks{};
    for (const auto& [key, tex] : names_) {
        if (!unique.insert(tex.get()).second) {
            saved += tex->bytes;
            continue;
        }
        bytes += tex->bytes;
        if (tex->compressed) {
            ++blocks;
            compressed += tex->bytes;
            levels += tex->levels;
        }
    }
    result["textures"] = unique.size();
    result["textureBytesEstimate"] = bytes;
    result["textureAliases"] = names_.size() - unique.size();
    result["textureBytesSaved"] = saved;
    if (index_ && (!index_->files.empty() || !index_->error.empty())) {
        auto& info = result["cookedTextures"];
        info = {{"format", "bc7"},
                {"textures", blocks},
                {"bytes", compressed},
                {"mipLevels", levels},
                {"failed", index_->failed.size()},
                {"qualityFallbacks", index_->fallback.size()}};
        if (!index_->error.empty())
            info["error"] = index_->error;
    }
}
#ifdef IFSCAPE_DEV
void Images::review(const Bytes& before, const Bytes& after) {
    const Key keys[]{{":review-before", false}, {":review-after", false}};
    const Image pair[]{before.empty() ? Image{} : decode(keys[0].first, before),
                       after.empty() ? Image{} : decode(keys[1].first, after)};
    for (int i = 0; i < 2; ++i) {
        if (auto it = names_.find(keys[i]); it != names_.end()) {
            d_.retire(it->second);
            names_.erase(it);
        }
        if (pair[i])
            names_[keys[i]] = pair[i];
    }
}
#endif
} // namespace ifscape::render::dx12
