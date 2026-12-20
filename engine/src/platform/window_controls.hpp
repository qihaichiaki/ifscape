#pragma once
#include "runtime/runtime.hpp"
#include <windows.h>
#include <GLFW/glfw3.h>
#include <GLFW/glfw3native.h>
#include <chrono>
#include <cstdio>
#include <future>

namespace ifscape {
// Display shortcuts are consumed by the host only on physical key presses.
// A game, a replay and a remote control session cannot request file writes.
class WindowControls {
    fs::path photos_;
    bool enabled_{},borderless_{},maximized_{},toggle_{},shot_{};
    int x_{},y_{},w_{},h_{};
    double hideAt_{};
    std::future<std::string> saving_;
    static std::string save(const fs::path& directory,std::function<Bytes()> encode) {
        const auto data=encode();
        if (data.empty() || data.size()>MAXDWORD) throw std::runtime_error("unexpected PNG length");
        fs::create_directories(directory);
        SYSTEMTIME now;
        GetLocalTime(&now);
        for (int suffix=0;suffix<100;++suffix) {
            char filename[64];
            std::snprintf(filename,sizeof(filename),"%04u%02u%02u-%02u%02u%02u-%03u-%02d.png",
                now.wYear,now.wMonth,now.wDay,now.wHour,now.wMinute,now.wSecond,now.wMilliseconds,suffix);
            const auto path=directory/filename;
            const HANDLE file=CreateFileW(path.c_str(),GENERIC_WRITE,0,nullptr,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,nullptr);
            if (file==INVALID_HANDLE_VALUE) {
                if (GetLastError()==ERROR_FILE_EXISTS) continue;
                break;
            }
            DWORD bytes{};
            const bool success=WriteFile(file,data.data(),DWORD(data.size()),&bytes,nullptr) && bytes==data.size();
            if (!CloseHandle(file) || !success) throw std::runtime_error("incomplete PNG");
            return filename;
        }
        throw std::runtime_error("cannot create screenshot");
    }
    void toggle(GLFWwindow* handle) {
        if (borderless_) {
            glfwSetWindowAttrib(handle,GLFW_DECORATED,GLFW_TRUE);
            glfwSetWindowSize(handle,w_,h_);
            glfwSetWindowPos(handle,x_,y_);
            if (maximized_) glfwMaximizeWindow(handle);
            borderless_=false;
            return;
        }
        const auto window=glfwGetWin32Window(handle);
        MONITORINFO info{};
        info.cbSize=sizeof(info);
        if (!GetMonitorInfoW(MonitorFromWindow(window,MONITOR_DEFAULTTONEAREST),&info)) return;
        maximized_=glfwGetWindowAttrib(handle,GLFW_MAXIMIZED)!=0;
        if (maximized_) glfwRestoreWindow(handle);
        glfwGetWindowPos(handle,&x_,&y_);
        glfwGetWindowSize(handle,&w_,&h_);
        const auto& r=info.rcMonitor;
        // Leave the OS display mode, refresh rate and other monitors alone.
        glfwSetWindowAttrib(handle,GLFW_DECORATED,GLFW_FALSE);
        SetWindowPos(window,HWND_TOP,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOACTIVATE);
        borderless_=true;
    }
    void notice(Runtime& runtime,std::string text) {
        runtime.playerNotice(std::move(text));
        hideAt_=glfwGetTime()+3.6;
    }
public:
    void setup(const Json& config,const fs::path& folder) {
        const auto keys=config.value("player",Json::object());
        enabled_=keys.value("fullscreen",false);
        if (!keys.value("screenshots",false)) return;
        const auto id=config.at("id").get<std::string>();
        if (id.empty() || id.size()>48 || id.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789_")!=id.npos)
            throw std::invalid_argument("invalid game id for screenshots");
        photos_=folder/id;
    }
    bool key(int code,bool press) {
        if (enabled_ && code==GLFW_KEY_F11) {
            if (press) toggle_=!toggle_;
            return true;
        }
        if (!photos_.empty() && code==GLFW_KEY_F10) {
            if (press) shot_=true;
            return true;
        }
        return false;
    }
    void beforeFrame(GLFWwindow* handle,Runtime& runtime) {
        if (toggle_) { toggle_=false; toggle(handle); }
        if (saving_.valid() && saving_.wait_for(std::chrono::seconds(0))==std::future_status::ready) {
            try { notice(runtime,"截图已保存   ·   photos/"+utf8(photos_.filename())+"/"+saving_.get()); }
            catch (const std::exception&) { notice(runtime,"截图保存失败"); }
        }
        if (shot_ || (hideAt_>0 && glfwGetTime()>=hideAt_)) {
            runtime.playerNotice({});
            hideAt_=0;
        }
    }
    void afterFrame(GLFWwindow* handle,Runtime& runtime) {
        if (!shot_) return;
        shot_=false;
        if (!runtime.active()) return;
        if (saving_.valid()) { notice(runtime,"正在保存截图"); return; }
        int w{},h{};
        glfwGetFramebufferSize(handle,&w,&h);
        try {
            if (w<=0 || h<=0 || uint64_t(w)*h>64u*1024*1024) throw std::runtime_error("bad capture size");
            auto encode = runtime.deferPng();
            if (!encode)
                throw std::runtime_error("no frame to save");
            saving_=std::async(std::launch::async,save,photos_,std::move(encode));
        } catch (const std::exception&) { notice(runtime,"截图保存失败"); }
    }
};
} // namespace ifscape
