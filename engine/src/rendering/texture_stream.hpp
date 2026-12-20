#pragma once
#include "gl.hpp"
#ifndef __EMSCRIPTEN__
#include <deque>

namespace ifscape::render {
namespace bc7 {
inline constexpr GLenum format = 0x8e8c;
inline constexpr size_t header = 148;
struct Level {
    int width, height;
    size_t offset, size;
};
std::vector<Level> layout(const Bytes& data);
} // namespace bc7

// Game-thread-only staging. No GL object is visible to draw calls until
// its last row and all mips are present, including after a short approach.
class TextureStream {
  public:
    explicit TextureStream(Assets& store) : store_(store) {}
    using Key = std::pair<std::string, bool>;
    struct Upload {
        uint64_t ticket{};
        Texture texture;
        std::vector<bc7::Level> levels;
        size_t level{};
        int row{};
        bool ready{};
    };
    void plan(const std::vector<Key>& requested, size_t limit);
    bool pump(bool pixelArt);
    std::optional<Upload> claim(const std::string& name, bool repeat);
    Json stats() const;

  private:
    Assets& store_;
    std::deque<Key> pending_;
    std::map<Key, Upload> staging_;
    size_t budget_{}, bytes_{}, peak_{};
    uint64_t total_{}, frames_{}, finished_{}, hits_{}, partial_{}, retired_{}, skipped_{}, failed_{};
    bool begin(Upload& out, const Key& key, WarmMedia media, bool pixelArt);
    void advance(Upload& out, WarmMedia media, size_t allowance);
};
} // namespace ifscape::render
#endif
