#pragma once
#include "core/runtime.hpp"
#include "render/gl.hpp"
#include <windows.h>
#include <chrono>

namespace ifscape {
// Local development only. An ordinary player invocation never creates or reads
// a mailbox. The host consumes immutable requests in between simulation ticks.
class Live {
public:
    explicit Live(fs::path directory) : folder_(std::move(directory)) {}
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
            const auto response=folder_/(base+".response");
            try {
                auto report=runtime.control(readJsonFile(pending),folder_/"captures"/base);
                publish(response,report);
            } catch (const std::exception& e) {
                publish(response,{{"ok",false},{"errors",{e.what()}}});
            }
            fs::remove(pending,ec);
            if (!runtime.active()) return;
        }
    }
    void finished(const Runtime& runtime) {
        if (folder_.empty() || !fs::is_directory(folder_)) return;
        Json released=runtime.released();
        released["gpuObjects"]=render::liveObjects;
        publish(folder_/"stopped.json",released);
    }
private:
    using Clock=std::chrono::steady_clock;
    fs::path folder_;
    Clock::time_point next_{};
    static void publish(const fs::path& path,const Json& document) {
        fs::path pending=path;
        pending+=".writing";
        writeJsonFile(pending,document);
        fs::rename(pending,path);
    }
};
} // namespace ifscape
