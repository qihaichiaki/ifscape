#include "gl.hpp"
#include "texture_stream.hpp"
#include <stb_image.h>
#include <stb_image_write.h>
#include <algorithm>
#include <stdexcept>
#ifdef IFSCAPE_DEV
#include <limits>
#endif

namespace ifscape::render {
namespace {
void upload(Texture& texture,int w,int h,const uint8_t* rgba,bool repeat,bool mips) {
    texture.width=w; texture.height=h;
    texture.bytes=size_t(w)*h*4;
    texture.bind();
    glPixelStorei(GL_UNPACK_ALIGNMENT,1);
    glTexImage2D(GL_TEXTURE_2D,0,GL_RGBA8,w,h,0,GL_RGBA,GL_UNSIGNED_BYTE,rgba);
    texture.filters(repeat, mips);
    if (mips) {
        glGenerateMipmap(GL_TEXTURE_2D);
        texture.bytes+=texture.bytes/3;
    }
    checkGL("texture upload");
}
void pngWrite(void* user,void* pixels,int length) {
    auto& result=*static_cast<Bytes*>(user);
    auto* p=static_cast<uint8_t*>(pixels);
    result.insert(result.end(),p,p+length);
}
} // namespace

void Texture::bind(int unit) const {
    glActiveTexture(GL_TEXTURE0+unit);
    glBindTexture(GL_TEXTURE_2D,id());
}
void Texture::filters(bool repeat, bool mips) const {
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER,
                    nearest ? GL_NEAREST
                    : mips  ? GL_LINEAR_MIPMAP_LINEAR
                            : GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, nearest ? GL_NEAREST : GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, repeat ? GL_REPEAT : GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, repeat ? GL_REPEAT : GL_CLAMP_TO_EDGE);
}
Textures::Textures(Assets& store) : assets_(store) {
    constexpr uint8_t solid[]{255,255,255,255};
    upload(white_,1,1,solid,false,false);
}
Textures::~Textures() = default;
const Texture& Textures::get(const std::string& name,bool repeat) {
    if (name.empty()) return white_;
    const auto key = std::make_pair(name, repeat);
    if (auto it = cache_.find(key); it != cache_.end())
        return it->second;
    if (auto it = aliases_.find(key); it != aliases_.end())
        return *it->second;
    if (repeat)
        if (auto* texture = cooked(name))
            return *texture;
    // Always resolve each path through Assets so live reload and feedback
    // still observe edits to just one of two initially identical files.
#ifndef __EMSCRIPTEN__
    auto staged = stream_ ? stream_->claim(name, repeat) : std::nullopt;
#endif
    ImagePixels prepared;
    const auto source = assets_.source(name, maxAssetBytes, &prepared);
    const auto sampler = std::tuple{source.identity, repeat, pixelArt && !repeat && name.starts_with("assets/")};
    if (auto it = uploaded_.find(sampler); it != uploaded_.end()) {
        aliases_.emplace(key, it->second);
        sharedBytes_ += it->second->bytes;
        return *it->second;
    }
#ifndef __EMSCRIPTEN__
    if (staged) {
        const auto& texture = cache_.emplace(key, std::move(staged->texture)).first->second;
        uploaded_.emplace(sampler, &texture);
        return texture;
    }
#endif
    const auto& texture = decode(name, source.data, repeat, std::move(prepared));
    uploaded_.emplace(sampler, &texture);
    return texture;
}
const Texture& Textures::embedded(const std::string& key,std::span<const uint8_t> bytes,bool repeat) {
    if (auto it=cache_.find({key,repeat});it!=cache_.end()) return it->second;
    if (auto it = aliases_.find({key, repeat}); it != aliases_.end())
        return *it->second;
    if (repeat)
        if (auto* texture = cooked(key))
            return *texture;
    return decode(key, bytes, repeat);
}
const Texture& Textures::decode(const std::string& key, std::span<const uint8_t> bytes, bool repeat,
                                ImagePixels prepared) {
    int w{},h{},n{};
    std::unique_ptr<uint8_t, void (*)(void*)> image(
        prepared.rgba ? nullptr : stbi_load_from_memory(bytes.data(), int(bytes.size()), &w, &h, &n, 4),
        stbi_image_free);
    if (!image && !prepared.rgba)
        throw std::runtime_error("texture " + key + ": " + stbi_failure_reason());
    Texture t;
    // Atlas texels must not blend with adjacent frames. Engine fonts,
    // review images and repeating 3D materials keep their own filtering.
    t.nearest=pixelArt && !repeat && key.starts_with("assets/");
    if (prepared.rgba)
        upload(t, prepared.width, prepared.height, prepared.rgba.get(), repeat, !t.nearest);
    else
        upload(t, w, h, image.get(), repeat, !t.nearest);
    return cache_.emplace(std::make_pair(key,repeat),std::move(t)).first->second;
}
#ifdef IFSCAPE_DEV
namespace {
Texture makeReviewTexture(const std::string& key,const Bytes& png) {
    // Validate the signature and the first chunk before invoking the decoder.
    constexpr uint8_t header[]{137,80,78,71,13,10,26,10,0,0,0,13,'I','H','D','R'};
    if (png.size()<33 || png.size()>size_t(std::numeric_limits<int>::max()) ||
        !std::equal(header,header+sizeof(header),png.begin()))
        throw std::runtime_error(key+": expected a PNG with an IHDR header");
    const auto dimension=[&](size_t offset) {
        uint32_t value=0;
        for (size_t i=0;i<4;++i) value=value*256+png[offset+i];
        return value;
    };
    const auto width=dimension(16),height=dimension(20);
    if (!width || !height || width>4096 || height>4096)
        throw std::runtime_error(key+": expected PNG dimensions from 1 to 4096");
    int w{},h{},n{};
    std::unique_ptr<uint8_t,void(*)(void*)> pixels(
        stbi_load_from_memory(png.data(),int(png.size()),&w,&h,&n,4),stbi_image_free);
    if (!pixels || w!=int(width) || h!=int(height))
        throw std::runtime_error(key+": PNG decode failed");
    Texture next;
    {
        struct Restore {
            GLint active{},texture{},alignment{};
            Restore() {
                glGetIntegerv(GL_ACTIVE_TEXTURE,&active);
                glActiveTexture(GL_TEXTURE0);
                glGetIntegerv(GL_TEXTURE_BINDING_2D,&texture);
                glGetIntegerv(GL_UNPACK_ALIGNMENT,&alignment);
            }
            ~Restore() {
                glPixelStorei(GL_UNPACK_ALIGNMENT,alignment);
                glBindTexture(GL_TEXTURE_2D,texture);
                glActiveTexture(active);
            }
        } restore;
        upload(next,w,h,pixels.get(),false,false);
    }
    return next;
}
} // namespace

void Textures::reviewImages(const Bytes& before,const Bytes& after) {
    // Decode and upload both images before retiring either existing slot.
    // A damaged second PNG must leave the previous pair available to draw.
    decltype(cache_) staged;
    const auto original=std::make_pair(std::string(":review-before"),false);
    const auto revision=std::make_pair(std::string(":review-after"),false);
    if (!before.empty()) staged.emplace(original,makeReviewTexture(original.first,before));
    if (!after.empty()) staged.emplace(revision,makeReviewTexture(revision.first,after));
    cache_.erase(original);
    cache_.erase(revision);
    cache_.merge(staged);
}
#endif
void Textures::trim(const Assets::Names& keep, std::set<const Texture*>& referenced) {
    const auto needed = [&](const auto& key) { return !key.first.starts_with("assets/") || keep.contains(key.first); };
    // If only a secondary name survives, transfer the map node. This keeps
    // the address used by retained glTF materials and discards the old name.
    std::map<const Texture*, decltype(cache_)::key_type> promote;
    std::erase_if(aliases_, [&](const auto& entry) {
        if (!needed(entry.first))
            return true;
        referenced.insert(entry.second);
        promote.try_emplace(entry.second, entry.first);
        return false;
    });
    for (auto it = cache_.begin(); it != cache_.end();) {
        auto node = it++;
        const auto* live = &node->second;
        if (needed(node->first))
            referenced.insert(live);
        else if (auto found = promote.find(live); found != promote.end()) {
            auto value = cache_.extract(node);
            value.key() = found->second;
            aliases_.erase(found->second);
            cache_.insert(std::move(value));
        }
    }
    sharedBytes_ = 0;
    for (const auto& [key, texture] : aliases_)
        sharedBytes_ += texture->bytes;
    const auto unreferenced = [&](const auto& row) { return !referenced.contains(row.second); };
    std::erase_if(uploaded_, unreferenced);
#if !defined(IFSCAPE_DEV) && !defined(__EMSCRIPTEN__)
    if (cooked_) {
        auto& store = *cooked_;
        std::erase_if(store.uploads, [&](const auto& entry) {
            if (!unreferenced(entry))
                return false;
            store.bytes -= entry.second->bytes;
            store.levels -= store.mipCounts.at(entry.first);
            store.mipCounts.erase(entry.first);
            return true;
        });
        std::erase_if(store.used, [&](const auto& row) {
            return !keep.contains(row.first) || !store.uploads.contains(row.second);
        });
    }
#endif
    std::erase_if(cache_, [&](const auto& row) { return !referenced.contains(&row.second); });
}
size_t Textures::bytes() const {
    size_t total=white_.bytes;
    for (const auto& [key,t]:cache_) total+=t.bytes;
    return total;
}
void readFramePixels(uint8_t* raw, int width, int height) {
    const size_t row=size_t(width)*4;
    glPixelStorei(GL_PACK_ALIGNMENT,1);
    glReadPixels(0, 0, width, height, GL_RGBA, GL_UNSIGNED_BYTE, raw);
    checkGL("capture");
    for (size_t y=0;y<size_t(height)/2;++y)
        std::swap_ranges(raw + row * y, raw + row * (y + 1), raw + row * (height - 1 - y));
}
std::function<Bytes()> readFrame(int width, int height) {
    const size_t row = size_t(width) * 4;
    Bytes raw(row * height);
    readFramePixels(raw.data(), width, height);
    return [raw=std::move(raw),width,height,row] {
        Bytes png;
        if (!stbi_write_png_to_func(pngWrite,&png,width,height,4,raw.data(),int(row)))
            throw std::runtime_error("PNG encoding failed");
        return png;
    };
}
} // namespace ifscape::render
