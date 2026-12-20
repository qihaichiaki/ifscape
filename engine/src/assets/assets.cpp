#include "assets.hpp"
#include "animation/rig.hpp"
#include "prefetch.hpp"
#ifdef IFSCAPE_DEV
#include "core/hash.hpp"
#endif
#include <fstream>
#include <cstring>
#include <stdexcept>
#include <algorithm>
#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#endif

namespace ifscape {
namespace {
uint64_t totalBytes{}, totalFiles{};
bool safeName(std::string_view key) {
    return !key.empty() && key.size()<=128 && std::all_of(key.begin(),key.end(),[](unsigned char c){
        return (c>='a' && c<='z') || (c>='A' && c<='Z') || (c>='0' && c<='9') || c=='_' || c=='-';
    });
}
void checkKey(const std::string& key) {
    if (!safeName(key)) throw std::invalid_argument("invalid storage key: "+key);
}
Json parse(const Bytes& data,std::string_view path) {
    try { return Json::parse(data.begin(),data.end()); }
    catch (const Json::exception& e) { throw std::runtime_error(std::string(path)+": "+e.what()); }
}
} // namespace

std::string assetExtension(std::string_view path) {
    const auto dot=path.find_last_of("./");
    if (dot==path.npos || path[dot]!='.') return {};
    std::string suffix(path.substr(dot));
    for (char& ch:suffix) if (ch>='A' && ch<='Z') ch+='a'-'A';
    return suffix;
}
std::string utf8(const fs::path& path) {
    const auto s = path.u8string();
    return {reinterpret_cast<const char*>(s.data()),s.size()};
}
fs::path pathFromUtf8(std::string_view value) {
    std::u8string text(value.begin(),value.end());
    return fs::path(text);
}
Bytes readBytes(const fs::path& path, size_t byteLimit) {
    std::ifstream input(path,std::ios::binary|std::ios::ate);
    if (!input) throw std::runtime_error("cannot open " + utf8(path));
    const auto size = input.tellg();
    if (size < 0 || size > std::streamoff(std::min(byteLimit, maxAssetBytes)))
        throw std::runtime_error("invalid asset size: " + utf8(path));
    Bytes result(static_cast<size_t>(size));
    input.seekg(0);
    if (size && !input.read(reinterpret_cast<char*>(result.data()),size))
        throw std::runtime_error("incomplete read: " + utf8(path));
    return result;
}
Json readJsonFile(const fs::path& path) { return parse(readBytes(path),utf8(path)); }
void writeBytes(const fs::path& path,std::span<const uint8_t> bytes) {
    if (path.has_parent_path()) fs::create_directories(path.parent_path());
    std::ofstream output(path,std::ios::binary|std::ios::trunc);
    output.write(reinterpret_cast<const char*>(bytes.data()),std::streamsize(bytes.size()));
    output.close();
    if (!output) throw std::runtime_error("cannot write " + utf8(path));
}
void writeJsonFile(const fs::path& path,const Json& value) {
    const auto text = value.dump(2)+"\n";
    writeBytes(path,{reinterpret_cast<const uint8_t*>(text.data()),text.size()});
}
fs::path Paths::resolve(std::string_view relative,[[maybe_unused]] bool exact) const {
    if (relative.empty() || relative[0]=='/' || relative.find_first_of(":\\")!=std::string_view::npos ||
        relative.find('\0')!=std::string_view::npos)
        throw std::invalid_argument("expected relative resource path: "+std::string(relative));
    auto path = pathFromUtf8(relative);
    for (const auto& component : path) if (component==".." || component==".")
        throw std::invalid_argument("invalid resource path: "+std::string(relative));
    fs::path root = data;
    if (!engine.empty() && relative.starts_with("engine/shaders/")) {
        root = engine; path = pathFromUtf8(relative.substr(7));
    } else if (!project.empty() && !relative.starts_with("engine/")) root = project;
    const auto file = root/path;
#ifndef __EMSCRIPTEN__
    const auto base = fs::weakly_canonical(root);
    const auto resolved = fs::weakly_canonical(file);
    const auto rel = resolved.lexically_relative(base);
    if (rel.empty() || *rel.begin()=="..") throw std::invalid_argument("resource outside root: "+utf8(file));
    // NTFS accepts old spellings after a case-only rename. Such a cache key
    // cannot prove identity with a Web mount, even if the bytes still match.
    if (exact && rel.generic_u8string()!=path.generic_u8string())
        throw std::invalid_argument("resource spelling changed: "+utf8(file));
#endif
    return file;
}

Assets::Assets(Paths paths) : paths_(std::move(paths)) {}
Assets::~Assets() { clear(); }
void Assets::clear() {
#ifndef __EMSCRIPTEN__
    prefetch_.reset();
#endif
    totalBytes -= resident_;
    totalFiles -= cache_.size();
    cache_.clear();
    dependencies_.clear();
    motions_.clear();
    pool_.clear();
    resident_ = size_ = hits_ = 0;
}
uint64_t Assets::liveBytes() { return totalBytes; }
uint64_t Assets::liveFiles() { return totalFiles; }
const Bytes& Assets::bytes(const std::string& name, size_t byteLimit) {
    return source(name, byteLimit).data;
}
bool Assets::Order::operator()(const Bytes& a, const Bytes& b) const {
    // Most unrelated files have different sizes or differ immediately.
    // A full byte comparison is required before sharing any storage.
    if (a.size() != b.size())
        return a.size() < b.size();
    return !a.empty() && std::memcmp(a.data(), b.data(), a.size()) < 0;
}
void Assets::prepareMedia(const std::vector<std::string>& files, size_t bytes) {
#ifndef __EMSCRIPTEN__
    if (!bytes) {
        prefetch_.reset();
        return;
    }
    if (!prefetch_)
        prefetch_ = std::make_unique<MediaPrefetch>(paths_);
    prefetch_->plan(files, bytes);
#else
    (void)files;
    (void)bytes;
#endif
}
#ifndef __EMSCRIPTEN__
WarmMedia Assets::warmMedia(const std::string& name) const {
    if (!prefetch_ || tracking_ || cached(name))
        return {};
    return prefetch_->peek(name);
}
void Assets::finishUpload(const std::string& name, uint64_t ticket, bool transient) {
    prefetch_->finishUpload(name, ticket, transient);
}
#endif
Bytes Assets::read(const std::string& name, size_t byteLimit, ImagePixels* pixels) {
#ifndef __EMSCRIPTEN__
    if (prefetch_ && !tracking_) {
        auto result = prefetch_->take(name, pixels);
        if (!result.empty()) {
            if (result.size() > byteLimit)
                throw std::runtime_error("invalid asset size: " + name);
            return result;
        }
    }
#else
    (void)pixels;
#endif
    return readBytes(paths_.resolve(name, assetExtension(name) == ".lua"), byteLimit);
}
Bytes Assets::transient(const std::string& name, size_t byteLimit) {
    return read(name, byteLimit, nullptr);
}
Assets::Source Assets::source(const std::string& name, size_t byteLimit, ImagePixels* pixels) {
    if (tracking_) tracking_->insert(name);
    const auto found = cache_.find(name);
    if (found != cache_.end()) {
        const auto& [data, record] = *found->second;
        if (data.size() > byteLimit)
            throw std::runtime_error("invalid asset size: " + name);
        ++hits_;
        return {data, record.identity};
    }
    auto data = read(name, byteLimit, pixels);
    auto [entry, created] = pool_.try_emplace(std::move(data), Content{++serial_, 0});
    try {
        cache_.emplace(name, entry);
    } catch (...) {
        if (created)
            pool_.erase(entry);
        throw;
    }
    const auto n = entry->first.size();
    if (created) {
        resident_ += n;
        totalBytes += n;
    }
    ++entry->second.references;
    size_ += n;
    ++totalFiles;
    return {entry->first, entry->second.identity};
}
void Assets::release(Pool::iterator entry) {
    const auto n = entry->first.size();
    size_ -= n;
    --totalFiles;
    if (--entry->second.references == 0) {
        resident_ -= n;
        totalBytes -= n;
        pool_.erase(entry);
    }
}
std::string Assets::text(const std::string& name) {
    const auto& data = bytes(name);
    return {data.begin(),data.end()};
}
Json Assets::json(const std::string& name) {
    const bool cached=cache_.contains(name);
    const auto& data=bytes(name);
    try { return parse(data,name); }
    catch (...) {
        // Failed first reads must be retryable without discarding unrelated
        // resources or invalidating references returned by earlier bytes().
        if (!cached) {
            release(cache_.at(name));
            cache_.erase(name);
        }
        throw;
    }
}
#ifdef IFSCAPE_DEV
void Assets::recordHashes(Json& versions) const {
    for (const auto& [name, content] : cache_) {
        if (name.starts_with("engine/") && !name.starts_with("engine/shaders/")) continue;
        const auto& bytes = content->first;
        auto& entry=versions[assetExtension(name)==".lua"?"scripts":"resources"][name];
        entry=sha256({reinterpret_cast<const char*>(bytes.data()),bytes.size()});
    }
}
#endif
Json Assets::stats(const Assets* data) const {
    Json files = Json::object();
    for (const auto& [name, content] : cache_)
        files[name] = content->first.size();
    uint64_t size=size_, hits=hits_;
    uint64_t resident = resident_, blobs = pool_.size();
    if (data) {
        hits+=data->hits_;
        resident += data->resident_;
        blobs += data->pool_.size();
        for (const auto& [name, content] : data->cache_) {
            const auto& bytes = content->first;
            if (!files.contains(name)) size+=bytes.size();
            files[name]=bytes.size();
        }
    }
    Json result = {{"count", files.size()},     {"bytes", size},  {"hits", hits},
                   {"residentBytes", resident}, {"blobs", blobs}, {"files", std::move(files)}};
#ifndef __EMSCRIPTEN__
    if (prefetch_)
        result["prefetch"] = prefetch_->stats();
#endif
    if (!motions_.empty()) {
        size_t live = 0, owners = 0;
        std::set<const animation::ClipLibrary::Entries*> tables;
        uint64_t logical = 0, residentKeys = 0;
        for (const auto& [name, item] : motions_) {
            const auto count = item.library.use_count();
            live += count != 0;
            owners += size_t(count);
            if (auto table = item.library.lock()) {
                logical += table->keyBytes;
                if (tables.insert(table->entries.get()).second)
                    residentKeys += table->keyBytes;
            }
        }
        result["animationLibraries"] = {{"indexed", motions_.size()}, {"live", live}, {"owners", owners}};
        if (live)
            result["animationTracks"] = {{"sets", tables.size()},
                                         {"logicalBytes", logical},
                                         {"keyBytes", residentKeys},
                                         {"sharedBytes", logical - residentKeys}};
    }
    return result;
}
bool Assets::unchanged(Json& report) const {
    // Use the actual bytes, including shader sources, font metrics and files
    // referenced by glTF. Size, mtime and an extension whitelist are insufficient.
    uint64_t checkedFiles=0, checkedBytes=0;
    for (const auto& [name, content] : cache_) {
        const auto& bytes = content->first;
        try {
            if (readBytes(paths_.resolve(name,true))==bytes) {
                ++checkedFiles;
                checkedBytes+=bytes.size();
                continue;
            }
        } catch (const std::exception&) {
            // A removed resource might no longer be referenced. Let a fresh
            // session decide whether it is required and produce diagnostics.
        }
        report["changedFile"]=name;
        break;
    }
    report["checkedFiles"]=checkedFiles;
    report["checkedBytes"]=checkedBytes;
    return checkedFiles==cache_.size();
}
Assets::Trial::Trial(Assets& assets) : owner_(&assets), hits_(assets.hits_) {
    if (assets.tracking_) throw std::logic_error("nested media reload");
    for (const auto& item:assets.cache_) existing_.insert(item.first);
    owner_->tracking_=&used_;
}
void Assets::Trial::commit(bool rebuilt) {
    // A fresh renderer enumerated every dependency, including glTF sidecars.
    // A shared renderer served GPU cache hits without consulting the raw files.
    owner_->tracking_=nullptr;
    if (rebuilt) owner_->retain(used_);
    owner_=nullptr;
}
Assets::Trial::~Trial() {
    if (!owner_) return;
    owner_->tracking_=nullptr;
    owner_->hits_=hits_;
    owner_->retain(existing_);
}
void Assets::dependencies(const std::string& name, Names files) {
    if (!files.empty())
        dependencies_.insert_or_assign(name, std::move(files));
}
Assets::Motion Assets::animations(const std::string& file, const Names& buffers,
                                  const std::function<Motion()>& decode) {
    // openDocument has already loaded and tracked every external buffer.
    // Identical glTF JSON at two paths can resolve different relative URIs.
    std::vector<uint64_t> sources;
    sources.reserve(1 + buffers.size());
    sources.push_back(cache_.at(file)->second.identity);
    for (const auto& key : buffers)
        sources.push_back(cache_.at(key)->second.identity);
    const auto found = motions_.find(file);
    if (found != motions_.end() && found->second.sources == sources)
        if (auto existing = found->second.library.lock())
            return existing;
    auto library = decode();
    // Compare only after resolving this model's own buffers, node bindings,
    // morph offsets and root curves. Different source paths retain separate
    // lifetime keys. No second index can pin data after trim or rollback.
    for (const auto& [name, entry] : motions_) {
        if (name == file)
            continue;
        if (auto prior = entry.library.lock(); prior && library->identical(*prior)) {
            library = std::make_shared<const animation::ClipLibrary>(*prior);
            break;
        }
    }
    motions_.insert_or_assign(file, MotionEntry{std::move(sources), library});
    return library;
}
void Assets::expand(Names& files) const {
    for (const auto& [key, refs] : dependencies_)
        if (files.contains(key))
            files.insert(refs.begin(), refs.end());
}
void Assets::trimMedia(const Names& files) {
    if (tracking_)
        return;
    std::erase_if(cache_, [&](const auto& row) {
        if (!row.first.starts_with("assets/") || files.contains(row.first))
            return false;
        const auto ext = assetExtension(row.first);
        if (ext != ".png" && ext != ".jpg" && ext != ".jpeg" && ext != ".glb" && ext != ".gltf" && ext != ".bin" &&
            ext != ".ibl" && ext != ".look" && ext != ".instances" && ext != ".irradiance")
            return false;
        release(row.second);
        return true;
    });
    trimIndexes();
}
void Assets::retain(const std::set<std::string>& names) {
    std::erase_if(cache_,[&](const auto& item) {
        if (names.contains(item.first)) return false;
        release(item.second);
        return true;
    });
    trimIndexes();
}
void Assets::trimIndexes() {
    std::erase_if(dependencies_, [&](const auto& row) { return !cache_.contains(row.first); });
    std::erase_if(motions_,
                  [&](const auto& row) { return !cache_.contains(row.first) || row.second.library.expired(); });
}

void Saves::configure(fs::path root,std::string project) {
    checkKey(project);
    if (project_!=project) memory_.clear();
    folder_ = std::move(root)/project;
    project_ = std::move(project);
}
void Saves::clearSandbox() { memory_.clear(); }
Json Saves::load(const std::string& key,Json fallback) const {
    checkKey(key);
    if (sandbox_ || memory_.contains(key)) {
        const auto it = memory_.find(key);
        return it==memory_.end() ? fallback : it->second;
    }
#ifdef __EMSCRIPTEN__
    const std::string id = "ifscape:"+project_+":"+key;
    char* data = reinterpret_cast<char*>(EM_ASM_PTR({
        try {
            const value = localStorage.getItem(UTF8ToString($0));
            return value===null ? 0 : stringToNewUTF8(value);
        } catch (e) { return 0; }
    },id.c_str()));
    if (!data) return fallback;
    std::string value(data); free(data);
    auto decoded = Json::parse(value,nullptr,false);
    return decoded.is_discarded() ? fallback : decoded;
#else
    const auto file = folder_/("save-"+key+".json");
    return fs::is_regular_file(file) ? readJsonFile(file) : fallback;
#endif
}
void Saves::save(const std::string& key,const Json& value) {
    checkKey(key);
    if (sandbox_) { memory_[key]=value; return; }
#ifdef __EMSCRIPTEN__
    const std::string id = "ifscape:"+project_+":"+key;
    const auto payload = value.dump();
    const int written = EM_ASM_INT({
        try { localStorage.setItem(UTF8ToString($0),UTF8ToString($1)); return 1; }
        catch(e) { return 0; }
    },id.c_str(),payload.c_str());
    if (!written) throw std::runtime_error("browser storage unavailable");
#else
    // Keep a failed write available to gameplay, even if the disk disconnects.
    memory_[key]=value;
    for (;;) {
        const auto file = folder_/("save-"+key+".json");
        try {
            fs::create_directories(folder_);
            auto pending=file;
            pending += ".new-"+std::to_string(reinterpret_cast<uintptr_t>(this));
            writeJsonFile(pending,value);
            fs::rename(pending,file);
            memory_.erase(key);
            return;
        } catch (const std::exception&) {
            auto alternate=rescue ? rescue() : fs::path{};
            if (alternate.empty()) throw std::runtime_error("存档未写入，暂存于本局内存  "+utf8(file));
            folder_=alternate/project_;
        }
    }
#endif
}
} // namespace ifscape
