#include "native_device.hpp"
#include "texture_stream.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape::render {
#if !defined(IFSCAPE_DEV) && !defined(__EMSCRIPTEN__)
using bc7::folder;
namespace bc7 {
void upload(Texture& texture, const Bytes& encoded, const std::vector<Level>& levels) {
    texture.width = levels.front().width;
    texture.height = levels.front().height;
    texture.bytes = encoded.size() - header;
    texture.bind();
    for (size_t i = 0; i < levels.size(); ++i) {
        const auto& m = levels[i];
        glCompressedTexImage2D(GL_TEXTURE_2D, GLint(i), format, m.width, m.height, 0, GLsizei(m.size),
                               encoded.data() + m.offset);
    }
    texture.filters(true, true);
    checkGL("BC7 texture upload");
}
} // namespace bc7

const std::string* Textures::encoded(const std::string& name) {
    if (!device().compute || !name.starts_with("assets/"))
        return nullptr;
    if (!cooked_)
        cooked_.emplace().load(assets_);
    return cooked_->lookup(name);
}
std::string Textures::warmPath(const MediaHint& hint) {
    if (hint.repeat) {
        if (const auto* key = encoded(hint.path)) {
            if (cooked_->uploads.contains(*key))
                return {};
            return std::string(folder) + *key + ".dds";
        }
    }
    return hint.path;
}
const Texture* Textures::cooked(const std::string& name) {
    const auto* encodedId = encoded(name);
    if (!encodedId)
        return nullptr;
    const auto& id = *encodedId;
    auto& store = *cooked_;
    const auto key = std::make_pair(name, true);
    if (auto prior = store.uploads.find(id); prior != store.uploads.end()) {
        aliases_.emplace(key, prior->second);
        sharedBytes_ += prior->second->bytes;
        store.used.emplace(name, id);
        return prior->second;
    }
    // Validate before allocating a GPU object. Discard the encoded copy
    // immediately after upload; the source remains available for fallback.
    try {
        const auto file = std::string(folder) + id + ".dds";
        auto staged = stream_ ? stream_->claim(file, true) : std::nullopt;
        const auto data = staged ? Bytes{} : assets_.transient(file, 96 * 1024 * 1024);
        auto levels = staged ? std::move(staged->levels) : bc7::layout(data);
        Texture texture = staged ? std::move(staged->texture) : Texture{};
        if (!staged)
            bc7::upload(texture, data, levels);
        const auto& stable = cache_.emplace(key, std::move(texture)).first->second;
        store.used.emplace(name, id);
        store.uploads.emplace(id, &stable);
        store.mipCounts.emplace(id, levels.size());
        store.bytes += stable.bytes;
        store.levels += levels.size();
        return &stable;
    } catch (const std::runtime_error& e) {
        store.failed.insert(id);
        if (store.error.empty())
            store.error = name + ": " + e.what();
        return nullptr;
    }
}

void Textures::describeCooked(Json& result) const {
    if (!cooked_ || (cooked_->files.empty() && cooked_->error.empty()))
        return;
    const auto& s = *cooked_;
    result["cookedTextures"] = {
        {"format", "bc7"},   {"textures", s.uploads.size()},          {"mipLevels", s.levels},    {"bytes", s.bytes},
        {"sources", s.used}, {"qualityFallbacks", s.fallback.size()}, {"failed", s.failed.size()}};
    if (!s.error.empty())
        result["cookedTextures"]["error"] = s.error;
}
#else
std::string Textures::warmPath(const MediaHint& hint) {
    return hint.path;
}
const Texture* Textures::cooked(const std::string&) {
    return nullptr;
}
void Textures::describeCooked(Json&) const {
}
#endif
} // namespace ifscape::render
