#pragma once
#include "assets/assets.hpp"
#include <array>
#include <memory>
#include <stdexcept>
#include <string_view>

namespace ifscape {

// Field 0 is the player's note. Field 1 is selectable, read-only detail text.
// Bounds are fractions of the entire client area. Font size is relative to its
// height. Layout may be refreshed every frame without stealing focus.
struct PlaytestIO {
    virtual ~PlaytestIO()=default;
    virtual void show(int field, Rect normalized, float fontFraction, bool focus=false)=0;
    virtual void hide(int field)=0;
    virtual void set(int field, const std::string& text)=0;
    virtual std::string text(int field)=0;
    virtual void open()=0;
    virtual std::string poll()=0; // One UTF-8 payload or an empty string while idle.
    virtual void save(const std::string& filename, const std::string& json)=0;
    virtual std::string nonce()=0;
};

std::unique_ptr<PlaytestIO> createPlaytestIO(void* parent, const fs::path& directory);

namespace playtest_io {
inline constexpr int maxBytes=48*1024*1024;
inline constexpr int noteLimit=1000;
using RandomId=std::array<unsigned char,12>;

inline std::string hexId(const RandomId& bytes) {
    constexpr char digits[]="0123456789abcdef";
    std::string value;
    value.reserve(2*bytes.size());
    for (auto b: bytes) {
        value+=digits[b>>4];
        value+=digits[b&15];
    }
    return value;
}

inline void checkField(int field) {
    if (field!=0 && field!=1) throw std::runtime_error("输入框编号无效");
}

inline void checkSave(const std::string& name, const std::string& json) {
    if (json.empty() || json.size()>maxBytes) throw std::runtime_error("反馈文件为空或超过 48 MiB");
    // The host supplies a filename, never a path. Keep Web and Windows names portable.
    if (name.empty() || name.front()=='.' || !name.ends_with(".json")
        || name.find_first_of("<>:\"/\\|?*")!=std::string::npos)
        throw std::runtime_error("反馈文件名无效");
    for (unsigned char c: name) if (c<32) throw std::runtime_error("反馈文件名无效");
    auto stem=name.substr(0,name.find('.'));
    while (!stem.empty() && stem.back()==' ') stem.pop_back();
    for (auto& c:stem) if (c>='a' && c<='z') c=char(c-'a'+'A');
    if (stem.empty() || stem=="CON" || stem=="NUL" || stem=="AUX" || stem=="PRN" ||
        (stem.size()==4 && (stem.starts_with("COM") || stem.starts_with("LPT")) &&
         stem[3]>='0' && stem[3]<='9')) throw std::runtime_error("反馈文件名无效");
}
} // namespace playtest_io
} // namespace ifscape
