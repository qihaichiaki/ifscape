#include "native_device.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape::render {
#if !defined(IFSCAPE_DEV) && !defined(__EMSCRIPTEN__)
namespace {
constexpr GLenum rgbaBptcUnorm = 0x8e8c;
constexpr std::string_view folder = "engine/cooked/textures/";
constexpr size_t header = 148;
void require(bool ok, const char* message) {
    if (!ok)
        throw std::runtime_error(message);
}
bool digest(const std::string& name) {
    return name.size() == 64 && name.find_first_not_of("0123456789abcdef") == std::string::npos;
}
struct Level {
    int width, height;
    size_t offset, size;
};
std::vector<Level> layout(const Bytes& data) {
    require(data.size() >= header, "short DDS header");
    auto u32 = [&](size_t p) {
        return uint32_t(data[p]) | (uint32_t(data[p + 1]) << 8) | (uint32_t(data[p + 2]) << 16) |
               (uint32_t(data[p + 3]) << 24);
    };
    require(u32(0) == 0x20534444 && u32(4) == 124 && u32(76) == 32 && u32(80) == 4 && u32(84) == 0x30315844,
            "expected a DX10 DDS");
    require(u32(128) == 98 && u32(132) == 3 && !u32(136) && u32(140) == 1, "expected one BC7 UNORM 2D texture");
    const auto maxSize = uint32_t(std::min(8192, device().textureSize));
    require(u32(12) > 0 && u32(16) > 0 && u32(12) <= maxSize && u32(16) <= maxSize, "invalid DDS dimensions");
    size_t offset = header;
    std::vector<Level> levels;
    for (int w = int(u32(16)), h = int(u32(12));; w = std::max(1, w / 2), h = std::max(1, h / 2)) {
        size_t bytes = size_t((w + 3) / 4) * ((h + 3) / 4) * 16;
        require(bytes <= data.size() - offset, "short BC7 mip level");
        levels.push_back({w, h, offset, bytes});
        offset += bytes;
        if (w == 1 && h == 1)
            break;
    }
    require(u32(20) == levels.front().size && u32(28) == levels.size() && offset == data.size(),
            "incomplete BC7 mip chain");
    for (size_t at = header; at < offset; at += 16)
        require((data[at] & 63) == 32 || (data[at] & 127) == 64, "unexpected BC7 block mode");
    return levels;
}
void upload(Texture& texture, const Bytes& encoded, const std::vector<Level>& levels) {
    texture.width = levels.front().width;
    texture.height = levels.front().height;
    texture.bytes = encoded.size() - header;
    texture.bind();
    for (size_t i = 0; i < levels.size(); ++i) {
        const auto& m = levels[i];
        glCompressedTexImage2D(GL_TEXTURE_2D, GLint(i), rgbaBptcUnorm, m.width, m.height, 0, GLsizei(m.size),
                               encoded.data() + m.offset);
    }
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
    checkGL("BC7 texture upload");
}
} // namespace

const std::string* Textures::encoded(const std::string& name) {
    if (!device().compute || !name.starts_with("assets/"))
        return nullptr;
    if (!cooked_) {
        auto& store = cooked_.emplace();
        try {
            const auto path = assets_.paths().resolve(std::string(folder) + "index.json");
            if (!fs::is_regular_file(path))
                return nullptr;
            const auto data = readBytes(path, 16 * 1024 * 1024);
            const auto index = Json::parse(data.begin(), data.end());
            require(index.at("format") == "ifscape.textures/1" && index.at("images").is_object(),
                    "unsupported texture index");
            for (const auto& [key, hash] : index.at("images").items()) {
                const auto& id = hash.get_ref<const std::string&>();
                require(key.starts_with("assets/") && digest(id), "invalid cooked texture name");
                store.index.emplace(key, id);
            }
            if (index.contains("fallback")) {
                require(index.at("fallback").is_array(), "expected a texture fallback list");
                for (const auto& hash : index.at("fallback"))
                    store.fallback.insert(hash.get<std::string>());
            }
        } catch (const std::exception& e) {
            store.index.clear();
            store.error = e.what();
        }
    }
    auto& store = *cooked_;
    auto found = store.index.find(name);
    if (found == store.index.end())
        return nullptr;
    const auto& id = found->second;
    if (store.fallback.contains(id) || store.failed.contains(id))
        return nullptr;
    return &id;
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
        const auto data = assets_.transient(std::string(folder) + id + ".dds", 96 * 1024 * 1024);
        const auto levels = layout(data);
        Texture texture;
        upload(texture, data, levels);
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
    if (!cooked_ || (cooked_->index.empty() && cooked_->error.empty()))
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
