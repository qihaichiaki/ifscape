#pragma once
#include "runtime/runtime.hpp"
#ifdef IFSCAPE_DEV
#include "preview_entities.hpp"
#include <memory>
#endif
#include <windows.h>
#include <chrono>
#include <cstring>

namespace ifscape {
// Local development only. An ordinary player invocation never creates or reads
// a mailbox. The host consumes immutable requests in between simulation ticks.
class Live {
public:
    explicit Live(fs::path directory) : folder_(std::move(directory)) {}
#ifdef IFSCAPE_DEV
    void allowInputPreview() { preview_ = true; }
    bool takeShowRequest() {
        const bool requested = show_;
        show_ = false;
        return requested;
    }
    // Sleep only after the first draw of an explicitly owned preview.
    // Keep pumping Win32 even when no more Studio commands are coming.
    bool waitForCommand(Runtime& runtime) {
        if (!standby_)
            return false;
        if (!runtime.paused()) {
            if (WaitForSingleObject(standby_->owner, 0) == WAIT_TIMEOUT)
                return false;
            runtime.context().quit();
            return true;
        }
        const auto reason = standby_->wait(!pending_.empty());
        if (reason == WAIT_OBJECT_0 || reason == WAIT_FAILED)
            runtime.context().quit();
        // A request can have arrived between the last scan and the wait.
        // Never apply the ordinary running-player poll interval on wake.
        next_ = {};
        return true;
    }
#endif
    void ready() {
        if (folder_.empty()) return;
        publish(folder_/"ready.json",{{"pid",GetCurrentProcessId()},{"version",version}});
    }
    void poll(Runtime& runtime) {
        if (folder_.empty()) return;
        const auto now=Clock::now();
        if (now<next_) return;
        next_=now+std::chrono::milliseconds(25);
        if (!fs::is_directory(folder_)) {
            runtime.context().quit();
            return;
        }
        if (!pending_.empty() && !consume(runtime)) return;
        for (const auto& request:fs::directory_iterator(folder_)) {
            const auto& path=request.path();
            if (path.extension()!=".request") continue;
            const auto base=utf8(path.stem());
            if (base.size()!=32 || base.find_first_not_of("0123456789abcdef")!=std::string::npos) continue;
            auto pending=path;
            pending.replace_extension(".processing");
            std::error_code ec;
            fs::rename(path,pending,ec);
            if (ec) continue;
            pending_=std::move(pending);
            deadline_=Clock::now()+std::chrono::milliseconds(500);
            if (!consume(runtime)) return;
        }
    }
    void finished(const Runtime& runtime, size_t gpuObjects) {
        if (folder_.empty() || !fs::is_directory(folder_)) return;
        Json released=runtime.released();
        released["gpuObjects"] = gpuObjects;
        publish(folder_/"stopped.json",released);
    }

private:
    using Clock=std::chrono::steady_clock;
    fs::path folder_,pending_;
    Clock::time_point next_{},deadline_{};
#ifdef IFSCAPE_DEV
    bool show_ = false, preview_ = false;
    struct Standby {
        HANDLE owner, changes;
        Standby(const fs::path& folder, const Json& pid) {
            if (!pid.is_number_integer() || pid <= 0 || pid > MAXDWORD || pid == GetCurrentProcessId())
                throw std::invalid_argument("expected a Studio owner process id");
            owner = OpenProcess(SYNCHRONIZE, FALSE, pid.get<DWORD>());
            if (!owner)
                throw std::runtime_error("could not watch the Studio owner process");
            changes = FindFirstChangeNotificationW(folder.c_str(), FALSE, FILE_NOTIFY_CHANGE_FILE_NAME);
        }
        Standby(const Standby&) = delete;
        Standby& operator=(const Standby&) = delete;
        ~Standby() {
            if (changes != INVALID_HANDLE_VALUE)
                FindCloseChangeNotification(changes);
            CloseHandle(owner);
        }
        DWORD wait(bool retry) {
            const HANDLE events[] = {owner, changes};
            const bool watch = changes != INVALID_HANDLE_VALUE;
            // Notifications can be coalesced. Always rearm before scanning
            // again, retry sharing violations early and bound the fallback.
            const auto result = MsgWaitForMultipleObjectsEx(watch ? 2 : 1, events,
                                                            retry   ? 4
                                                            : watch ? 250
                                                                    : 10,
                                                            QS_ALLINPUT, MWMO_INPUTAVAILABLE);
            if (watch && result == WAIT_OBJECT_0 + 1 && !FindNextChangeNotification(changes)) {
                FindCloseChangeNotification(changes);
                changes = INVALID_HANDLE_VALUE;
            }
            return result;
        }
    };
    std::unique_ptr<Standby> standby_;
    PreviewEntities entities_;
    // Only the owner of this mailbox can opt in, one request at a time.
    // The command carries no file name, pointer, handle or mapping name.
    static bool previewPixels(const std::string& token, const Graphics& graphics, int width, int height) {
        if (width <= 0 || height <= 0 || width > 4096 || height > 4096)
            return false;
        const auto name = "Local\\Ifscape.Studio.Frame." + std::to_string(GetCurrentProcessId()) + "." + token;
        const DWORD access = FILE_MAP_READ | FILE_MAP_WRITE;
        HANDLE mapping = OpenFileMappingA(access, FALSE, name.c_str());
        if (!mapping)
            return false;
        // The host creates exactly one bounded buffer, header then RGBA8.
        // Match the geometry and request token before touching any pixels.
        const size_t length = 48 + size_t(width) * height * 4;
        auto* data = static_cast<uint8_t*>(MapViewOfFile(mapping, access, 0, 0, length));
        CloseHandle(mapping);
        if (!data)
            return false;
        struct View {
            uint8_t* data;
            ~View() { UnmapViewOfFile(data); }
        } view{data};
        const uint32_t size[] = {uint32_t(width), uint32_t(height)};
        if (std::memcmp(data, "IFSRGBA1", 8) != 0 || std::memcmp(data + 8, size, 8) != 0 ||
            std::memcmp(data + 16, token.data(), 32) != 0)
            return false;
        return graphics.readPixels(width, height, {data + 48, length - 48});
    }
#endif
    bool consume(Runtime& runtime) {
        const auto base=utf8(pending_.stem());
        const auto response=folder_/(base+".response");
        try {
            Bytes bytes;
            try {
                bytes=readBytes(pending_);
            } catch (const std::runtime_error&) {
                // NTFS may expose the renamed request before its writer has
                // released the last handle. Let the frame run and retry only
                // the read, never an operation with possible side effects.
                if (Clock::now()<deadline_) return false;
                throw;
            }
            const auto request = Json::parse(bytes);
            Json report;
#ifdef IFSCAPE_DEV
            if (request.value("op", "") == "session") {
                if (!runtime.playtest())
                    throw std::logic_error("no development session");
                const bool show = request.value("action", "") == "resume" && request.value("show", false);
                Playtest::FrameWriter writer;
                if (preview_ && request.value("previewFrame", "") == "rgba8")
                    writer = [&](const Graphics& graphics, int width, int height) {
                        return previewPixels(base, graphics, width, height);
                    };
                Playtest::Inspector inspect;
                if (preview_ && request.contains("entityBase"))
                    inspect = [&](const Runtime& rt, Json& result) {
                        return entities_.capture(rt, request, base, result);
                    };
                if (request.value("action", "") == "standby" && preview_) {
                    report = runtime.playtest()->session({{"action", "status"}}, true);
                    if (standby_ || !runtime.paused() || runtime.playtest()->opened())
                        throw std::invalid_argument("standby requires a paused, unowned, hidden preview");
                    standby_ = std::make_unique<Standby>(folder_, request.at("ownerPid"));
                } else
                    report = runtime.playtest()->session(request, preview_, writer, inspect);
                if (show && report.at("ok") == true) {
                    show_ = true;
                    preview_ = false;
                    standby_.reset();
                    entities_.clear();
                }
            } else if (preview_ && request.value("studioPlayback", false))
                report = runtime.control(request, folder_ / "captures" / base, Runtime::Inspection::progress);
            else
#endif
                report = runtime.control(request, folder_ / "captures" / base);
            publish(response,report);
        } catch (const std::exception& e) {
            publish(response,{{"ok",false},{"errors",{e.what()}}});
        }
        std::error_code ec;
        fs::remove(pending_,ec);
        pending_.clear();
        return runtime.active();
    }
    static void publish(const fs::path& path,const Json& document) {
        fs::path pending=path;
        pending+=".writing";
        writeJsonFile(pending,document);
        fs::rename(pending,path);
    }
};
} // namespace ifscape
