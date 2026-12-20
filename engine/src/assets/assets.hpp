#pragma once
#include <ifscape/ifscape.hpp>
#include <filesystem>
#include <functional>
#include <span>

namespace ifscape {
namespace animation {
struct ClipLibrary;
struct Rig;
}
namespace fs = std::filesystem;
using Bytes = std::vector<uint8_t>;
inline constexpr size_t maxAssetBytes = 512 * 1024 * 1024;

std::string utf8(const fs::path& path);
std::string assetExtension(std::string_view path);
fs::path pathFromUtf8(std::string_view value);
Bytes readBytes(const fs::path& path, size_t byteLimit = maxAssetBytes);
Json readJsonFile(const fs::path& path);
void writeBytes(const fs::path& path,std::span<const uint8_t> bytes);
void writeJsonFile(const fs::path& path,const Json& value);
#if defined(__EMSCRIPTEN__) || defined(IFSCAPE_DEV)
std::string pngUrl(const Bytes& png);
#endif

struct Paths {
    fs::path data;
    fs::path project; // development mount
    fs::path engine;  // development shader mount
    fs::path saves;
    fs::path resolve(std::string_view relative,bool exact=false) const;
};

struct ImagePixels {
    std::shared_ptr<uint8_t> rgba;
    int width{}, height{};
    size_t bytes() const { return rgba ? size_t(width) * height * 4 : 0; }
};
struct MediaHint {
    std::string path;
    bool repeat{};
};
#ifndef __EMSCRIPTEN__
namespace render {
struct MeshPacket;
}
struct PreparedGeometry {
    std::shared_ptr<render::MeshPacket> model;
    size_t bytes{};
    const animation::Rig* rig{};
};
using PrepareGeometry =
    std::function<PreparedGeometry(const Paths&, const std::string&, std::span<const uint8_t>, size_t)>;
// The worker never touches a ready payload. Borrowed by the game thread
// until the next plan change or consumption. A zero ticket means no job remains.
struct WarmMedia {
    uint64_t ticket{};
    const Bytes* data{};
    const ImagePixels* image{};
    render::MeshPacket* model{};
    const animation::Rig* rig{};
};
#endif
class MediaPrefetch;

class Assets {
public:
  // Distinct logical paths stay visible to reload and audit. An identity
  // is never recycled within this store, including after a rejected trial.
  struct Source {
      const Bytes& data;
      uint64_t identity;
  };
    explicit Assets(Paths paths);
    ~Assets();
    Assets(const Assets&) = delete;
    Assets& operator=(const Assets&) = delete;
    const Bytes& bytes(const std::string& name, size_t byteLimit = maxAssetBytes);
    Source source(const std::string& name, size_t byteLimit = maxAssetBytes, ImagePixels* pixels = nullptr);
    Bytes transient(const std::string& name, size_t byteLimit);
#ifndef __EMSCRIPTEN__
    void prepareMedia(const std::vector<std::string>& files, size_t bytes, PrepareGeometry decoder = {});
    WarmMedia warmMedia(const std::string& name) const;
    void finishUpload(const std::string& name, uint64_t ticket, bool transient);
#endif
    bool cached(const std::string& name) const { return cache_.contains(name); }
    std::string text(const std::string& name);
    Json json(const std::string& name);
    // Sidecar names and embedded texture keys, kept for as long as the
    // owning glTF remains resident. Only used by additive scene transfers.
    using Names = std::set<std::string>;
    using Motion = std::shared_ptr<const animation::ClipLibrary>;
    Motion animations(const std::string& file, const Names& buffers, const std::function<Motion()>& decode);
    void dependencies(const std::string& name, Names files);
    void expand(Names& files) const;
    void trimMedia(const Names& files);
    Json stats(const Assets* data=nullptr) const;
    size_t count() const { return cache_.size(); }
    bool unchanged(Json& report) const;
#ifdef IFSCAPE_DEV
    void recordHashes(Json& versions) const;
#endif
    // Reused media are immutable. A rejected candidate may only have added
    // cache entries, never changed a file already held by the active player.
    class Trial {
    public:
        explicit Trial(Assets& assets);
        ~Trial();
        Trial(const Trial&) = delete;
        Trial& operator=(const Trial&) = delete;
        void commit(bool rebuilt);
    private:
        Assets* owner_;
        uint64_t hits_;
        std::set<std::string> existing_, used_;
    };
    const Paths& paths() const { return paths_; }
    void clear();
    static uint64_t liveBytes();
    static uint64_t liveFiles();
private:
    Paths paths_;
#ifndef __EMSCRIPTEN__
    std::unique_ptr<MediaPrefetch> prefetch_;
#endif
    Bytes read(const std::string& name, size_t byteLimit, ImagePixels* pixels);
    struct Order {
        bool operator()(const Bytes& a, const Bytes& b) const;
    };
    struct Content {
        uint64_t identity;
        size_t references;
    };
    using Pool = std::map<Bytes, Content, Order>;
    Pool pool_;
    std::map<std::string, Pool::iterator> cache_;
    std::map<std::string, Names> dependencies_;
    struct MotionEntry {
        std::vector<uint64_t> sources;
        std::weak_ptr<const animation::ClipLibrary> library;
    };
    std::map<std::string, MotionEntry> motions_;
    void trimIndexes();
    uint64_t serial_{}, resident_{};
    void release(Pool::iterator);
    std::set<std::string>* tracking_=nullptr;
    void retain(const std::set<std::string>& names);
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
    std::function<fs::path()> rescue;
private:
    bool sandbox_;
    fs::path folder_;
    std::string project_;
    std::map<std::string,Json> memory_;
};
} // namespace ifscape
