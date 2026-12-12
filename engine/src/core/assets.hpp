#pragma once
#include <ifscape/ifscape.hpp>
#include <filesystem>
#include <span>

namespace ifscape {
namespace fs = std::filesystem;
using Bytes = std::vector<uint8_t>;

std::string utf8(const fs::path& path);
std::string assetExtension(std::string_view path);
fs::path pathFromUtf8(std::string_view value);
Bytes readBytes(const fs::path& path);
Json readJsonFile(const fs::path& path);
void writeBytes(const fs::path& path,std::span<const uint8_t> bytes);
void writeJsonFile(const fs::path& path,const Json& value);

struct Paths {
    fs::path data;
    fs::path project; // development mount
    fs::path engine;  // development shader mount
    fs::path saves;
    fs::path resolve(std::string_view relative) const;
};

class Assets {
public:
    explicit Assets(Paths paths);
    ~Assets();
    Assets(const Assets&) = delete;
    Assets& operator=(const Assets&) = delete;
    const Bytes& bytes(const std::string& name);
    std::string text(const std::string& name);
    Json json(const std::string& name);
    Json stats() const;
    const Paths& paths() const { return paths_; }
    void clear();
    static uint64_t liveBytes();
    static uint64_t liveFiles();
private:
    Paths paths_;
    std::map<std::string,Bytes> cache_;
    uint64_t hits_ = 0, size_ = 0;
};

// During deterministic replays writes stay in memory and cannot affect a player's saves.
class Saves {
public:
    explicit Saves(bool sandbox) : sandbox_(sandbox) {}
    void configure(fs::path root,std::string project);
    Json load(const std::string& key,Json fallback) const;
    void save(const std::string& key,const Json& value);
    void clearSandbox();
private:
    bool sandbox_;
    fs::path folder_;
    std::string project_;
    std::map<std::string,Json> memory_;
};
} // namespace ifscape
