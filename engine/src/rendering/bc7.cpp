#include "bc7.hpp"
#include <algorithm>
#include <stdexcept>

namespace ifscape::render::bc7 {
namespace {
void require(bool ok, const char* message) {
    if (!ok)
        throw std::runtime_error(message);
}
bool digest(const std::string& name) {
    return name.size() == 64 && name.find_first_not_of("0123456789abcdef") == std::string::npos;
}
} // namespace
std::vector<Level> layout(const Bytes& data) {
    require(data.size() >= header, "short DDS header");
    auto u32 = [&](size_t p) {
        return uint32_t(data[p]) | (uint32_t(data[p + 1]) << 8) | (uint32_t(data[p + 2]) << 16) |
               (uint32_t(data[p + 3]) << 24);
    };
    require(u32(0) == 0x20534444 && u32(4) == 124 && u32(76) == 32 && u32(80) == 4 && u32(84) == 0x30315844,
            "expected a DX10 DDS");
    require(u32(128) == 98 && u32(132) == 3 && !u32(136) && u32(140) == 1, "expected one BC7 UNORM 2D texture");
    const auto maxSize = uint32_t(8192);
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

void Index::load(const Assets& assets) {
    try {
        const auto path = assets.paths().resolve(std::string(folder) + "index.json");
        if (!fs::is_regular_file(path))
            return;
        const auto data = readBytes(path, 16 * 1024 * 1024);
        const auto index = Json::parse(data.begin(), data.end());
        require(index.at("format") == "ifscape.textures/1" && index.at("images").is_object(),
                "unsupported texture index");
        for (const auto& [key, hash] : index.at("images").items()) {
            const auto& id = hash.get_ref<const std::string&>();
            require(key.starts_with("assets/") && digest(id), "invalid cooked texture name");
            files.emplace(key, id);
        }
        if (index.contains("fallback")) {
            require(index.at("fallback").is_array(), "expected a texture fallback list");
            for (const auto& hash : index.at("fallback"))
                fallback.insert(hash.get<std::string>());
        }
    } catch (const std::exception& e) {
        files.clear();
        error = e.what();
    }
}
const std::string* Index::lookup(const std::string& name) const {
    auto found = files.find(name);
    if (found == files.end())
        return nullptr;
    const auto& id = found->second;
    if (fallback.contains(id) || failed.contains(id))
        return nullptr;
    return &id;
}
} // namespace ifscape::render::bc7
