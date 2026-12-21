#include "runtime/runtime.hpp"
#include "glfw_gamepads.hpp"
#include "rendering/gl.hpp"
#include "rendering/native_device.hpp"
#include "rendering/dx12/host.hpp"
#include <GLFW/glfw3.h>
#include <windows.h>
#include <imm.h>
#include <shellapi.h>
#include <commctrl.h>
#define GLFW_EXPOSE_NATIVE_WIN32
#include <GLFW/glfw3native.h>
#ifndef IFSCAPE_RELEASE
#include "replay/paced_replay.hpp"
#include <chrono>
#include "live.hpp"
#include "replay_files.hpp"
#endif
#include "windows_paths.hpp"
#include "window_controls.hpp"
#include "relative_mouse.hpp"
#include <algorithm>
#include <cstdio>
#include <stdexcept>
#include <string>
#include <vector>

namespace ifscape {
namespace {
#ifndef IFSCAPE_RELEASE
struct Args {
    fs::path script, report, output, project, engine, control, record;
    std::string renderer;
#ifdef IFSCAPE_DEV
    fs::path feedback;
#endif
    bool headless=false, hidden=false, paused=false;
    Args() {
        int count{};
        auto words=CommandLineToArgvW(GetCommandLineW(),&count);
        if (!words) throw std::runtime_error("cannot parse command line");
        std::vector<std::wstring> args(words+1,words+count);
        LocalFree(words);
        for (size_t i=0;i<args.size();++i) {
            const auto& option=args[i];
            if (option==L"--headless") { headless=true; continue; }
            if (option==L"--hidden") { hidden=true; continue; }
            if (option==L"--paused") { paused=true; continue; }
            if (++i == args.size())
                throw std::runtime_error("option requires a value");
            if (option == L"--renderer") {
                renderer = utf8(args[i]);
                continue;
            }
            auto path=fs::absolute(args[i]);
            if (option==L"--script") script=path;
#ifdef IFSCAPE_DEV
            else if (option==L"--feedback") feedback=path;
#endif
            else if (option==L"--record") record=path;
            else if (option==L"--report") report=path;
            else if (option==L"--out") output=path;
            else if (option==L"--project") project=path;
            else if (option==L"--engine") engine=path;
            else if (option==L"--control-dir") control=path;
            else throw std::runtime_error("unknown option "+utf8(option));
        }
        if (headless && script.empty()) throw std::runtime_error("--headless requires --script");
        if (headless && !renderer.empty())
            throw std::runtime_error("--renderer cannot be used with --headless");
        if (!record.empty() && (!script.empty() || fs::exists(record)))
            throw std::runtime_error("--record requires an interactive player and a new output file");
        if ((hidden || paused) && control.empty()) throw std::runtime_error("--hidden and --paused require --control-dir");
        if (output.empty()) output=report.empty()?fs::current_path():report.parent_path();
    }
};
#endif
fs::path moduleDirectory() {
    std::wstring exe(32768,L'\0');
    DWORD used=GetModuleFileNameW(nullptr,exe.data(),DWORD(exe.size()));
    if (!used || used>=exe.size()) throw std::runtime_error("missing executable path");
    exe.resize(used);
    return fs::path(exe).parent_path();
}
std::string keyName(int key) {
    if ((key>=GLFW_KEY_A && key<=GLFW_KEY_Z) || (key>=GLFW_KEY_0 && key<=GLFW_KEY_9))
        return std::string(1,char(key));
    if (key>=GLFW_KEY_F1 && key<=GLFW_KEY_F12) return "F"+std::to_string(key-GLFW_KEY_F1+1);
    switch (key) {
    case GLFW_KEY_LEFT: return "LEFT"; case GLFW_KEY_RIGHT:return "RIGHT";
    case GLFW_KEY_UP:return "UP"; case GLFW_KEY_DOWN:return "DOWN";
    case GLFW_KEY_SPACE:return "SPACE"; case GLFW_KEY_ENTER:case GLFW_KEY_KP_ENTER:return "ENTER";
    case GLFW_KEY_TAB:return "TAB"; case GLFW_KEY_ESCAPE:return "ESCAPE";
    case GLFW_KEY_BACKSPACE:return "BACKSPACE"; case GLFW_KEY_DELETE:return "DELETE";
    case GLFW_KEY_LEFT_SHIFT:case GLFW_KEY_RIGHT_SHIFT:return "SHIFT";
    case GLFW_KEY_LEFT_CONTROL:case GLFW_KEY_RIGHT_CONTROL:return "CTRL";
    case GLFW_KEY_LEFT_ALT:case GLFW_KEY_RIGHT_ALT:return "ALT";
    default: return {};
    }
}
class Window {
    WindowControls controls_;
    RelativeMouse mouse_;
    bool relativeMouse_{}, signedModules_{}, smooth3D_{};
    std::unique_ptr<render::dx12::Host> direct_;
    Runtime* running_{};
public:
    GLFWwindow* handle{};
    HANDLE frameTimer{};
    bool initialized=false;
#ifndef IFSCAPE_RELEASE
    const std::chrono::steady_clock::time_point opening=std::chrono::steady_clock::now();
#endif
    ~Window() {
        direct_.reset();
        if (frameTimer) CloseHandle(frameTimer);
        if (handle) {
            RemoveWindowSubclass(glfwGetWin32Window(handle),buttonPosition,1);
            glfwDestroyWindow(handle);
        }
        if (initialized) glfwTerminate();
    }
    static void fitWorkarea(int& width, int& height) {
        int w, h, x, y;
        glfwGetMonitorWorkarea(glfwGetPrimaryMonitor(), &x, &y, &w, &h);
        const float factor = std::min({1.f, .94f * w / width, .90f * h / height});
        width = std::max(1, int(width * factor));
        height = std::max(1, int(height * factor));
    }
    void open(const Json& config, bool scripted, const fs::path& photos, std::string path = {}) {
        controls_.setup(config,photos);
        const auto player = config.value("player", Json::object());
        relativeMouse_ = player.value("relativeMouse", false);
        smooth3D_ = player.value("smooth3D", false);
        signedModules_ = player.value("windowsMicrosoftSignedOnly", false);
        if (path.empty())
            path = player.value("windowsRenderer", "auto");
        if (path != "auto" && path != "gl43" && path != "d3d12")
            throw std::invalid_argument("player.windowsRenderer must be auto, gl43 or d3d12");
        initialized=glfwInit()==GLFW_TRUE;
        if (!initialized) throw std::runtime_error("GLFW initialization failed");
        glfwWindowHint(GLFW_VISIBLE,GLFW_FALSE);
        // A Windows title bar imposes a DPI-dependent minimum client width.
        // Hidden previews and replay captures need the exact pixels requested.
        if (scripted)
            glfwWindowHint(GLFW_DECORATED, GLFW_FALSE);
        int width=config.at("width"),height=config.at("height");
        if (!scripted)
            fitWorkarea(width, height);
        const auto name = config.at("title").get<std::string>();
        if (path != "gl43") {
            glfwWindowHint(GLFW_CLIENT_API, GLFW_NO_API);
            handle = glfwCreateWindow(width, height, name.c_str(), nullptr, nullptr);
            if (!handle)
                throw std::runtime_error("cannot create native D3D12 window");
            direct_ = render::dx12::open(glfwGetWin32Window(handle), path == "auto");
            if (direct_)
                return;
            glfwDestroyWindow(handle);
            handle = nullptr;
            glfwWindowHint(GLFW_CLIENT_API, GLFW_OPENGL_API);
        }
        glfwWindowHint(GLFW_OPENGL_PROFILE, GLFW_OPENGL_CORE_PROFILE);
        glfwWindowHint(GLFW_SAMPLES, 4);
        glfwWindowHint(GLFW_CONTEXT_VERSION_MAJOR, 4);
        glfwWindowHint(GLFW_CONTEXT_VERSION_MINOR, 3);
        handle = glfwCreateWindow(width, height, name.c_str(), nullptr, nullptr);
        if (!handle)
            throw std::runtime_error("cannot create OpenGL 4.3 window");
        glfwMakeContextCurrent(handle);
        render::loadNativeDevice(glfwGetProcAddress, path);
        glfwSwapInterval(scripted?0:1);
    }
    GraphicsFactory graphics() {
        if (direct_)
            return [this](Assets& assets) { return direct_->renderer(assets); };
        return render::createRenderer;
    }
    size_t liveGpu() const { return direct_ ? direct_->renderers() : render::liveObjects; }
    void prepareOutput(Runtime& runtime) {
        // Some Windows GL drivers defer work until the first swap after
        // device threads start. Submit an empty hidden buffer now, so the
        // driver and CPU asset decoding can proceed at the same time.
        runtime.prepareAudio();
        if (direct_)
            return;
        glClearColor(.017f,.024f,.038f,1);
        glClear(GL_COLOR_BUFFER_BIT);
        glfwSwapBuffers(handle);
    }
    static Window& owner(GLFWwindow* w) { return *static_cast<Window*>(glfwGetWindowUserPointer(w)); }
    static Runtime& app(GLFWwindow* w) { return *owner(w).running_; }
    void makeTimer() {
        // A hidden window cannot rely on vsync. Keep the timer process-local.
        frameTimer=CreateWaitableTimerExW(nullptr,nullptr,CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                         TIMER_MODIFY_STATE|SYNCHRONIZE);
    }
    void waitUntil(double deadline) {
        const double spare=deadline-glfwGetTime();
        if (spare<=0) return;
        LARGE_INTEGER interval;
        interval.QuadPart=-std::max<LONGLONG>(1,LONGLONG(spare*10000000));
        if (frameTimer && SetWaitableTimer(frameTimer,&interval,0,nullptr,nullptr,FALSE))
            WaitForSingleObject(frameTimer,100);
        else glfwWaitEventsTimeout(spare);
    }
#ifndef IFSCAPE_RELEASE
    Json pace(Runtime& runtime,const Json& script,const fs::path& output) {
        if (!handle) throw std::invalid_argument("pace requires a graphics host");
        const auto hz=script.at("pace").value("hz",60);
        if (hz<24 || hz>360) throw std::invalid_argument("pace.hz must be in [24,360]");
        makeTimer();
        PacedReplay playback(runtime,script,output);
        const double startupMs=std::chrono::duration<double,std::milli>(
            std::chrono::steady_clock::now()-opening).count();
        double last=glfwGetTime(), deadline=last;
        bool more=true;
        while (more) {
            deadline=std::max(deadline+1./hz,last);
            waitUntil(deadline);
            glfwPollEvents();
            const double now=glfwGetTime();
            more=playback.frame(now-last);
            last=now;
            if (!direct_)
                glfwSwapBuffers(handle);
        }
        auto result=playback.finish();
        result["pace"]["nativeStartupMs"]=startupMs;
        result["pace"]["targetHz"]=hz;
        return result;
    }
#endif
    static void move(GLFWwindow* w,double x,double y) {
        // WM_BUTTON coordinates are in the client area even in raw mode.
        // Never feed them into the unbounded virtual cursor.
        if (owner(w).mouse_.captured()) return;
        int lw,lh,fw,fh;
        glfwGetWindowSize(w,&lw,&lh); glfwGetFramebufferSize(w,&fw,&fh);
        if (lw<=0 || lh<=0 || fw<=0 || fh<=0) return;
        auto& runtime=app(w);
        const auto p=runtime.pointer(Vec2(x*fw/lw,y*fh/lh));
#ifdef IFSCAPE_DEV
        if (auto* panel=runtime.playtest();panel && panel->move(p)) return;
#endif
        runtime.context().input.move(p);
    }
    // GLFW reports which button changed, but glfwGetCursorPos queries the
    // desktop at dispatch time. Use the coordinates attached to this event
    // before GLFW delivers its callback, even if no mouse move preceded it.
    static LRESULT CALLBACK buttonPosition(HWND window,UINT msg,WPARAM key,LPARAM point,
                                            UINT_PTR,DWORD_PTR data) {
        switch (msg) {
        case WM_LBUTTONDOWN: case WM_LBUTTONUP:
        case WM_MBUTTONDOWN: case WM_MBUTTONUP:
        case WM_RBUTTONDOWN: case WM_RBUTTONUP: {
            auto* w=reinterpret_cast<GLFWwindow*>(data);
            if (app(w).active()) move(w,static_cast<short>(LOWORD(point)),static_cast<short>(HIWORD(point)));
            break;
        }
        }
        return DefSubclassProc(window,msg,key,point);
    }
#ifndef IFSCAPE_RELEASE
    void run(Runtime& runtime,Live& live,bool hidden) {
#else
    void run(Runtime& runtime) {
        constexpr bool hidden=false;
#endif
        auto* w=handle;
        running_=&runtime;
        glfwSetWindowUserPointer(w,this);
        // Opt in only for interactive players. Initialize graphics and sound
        // first so the host can load its device drivers before presentation.
        if (signedModules_) {
            // Keep failed optional module loads in the calling code. A shell
            // launch can otherwise turn each rejected load into a modal
            // "Bad Image" prompt, including on a background thread.
            SetErrorMode(GetErrorMode() | SEM_FAILCRITICALERRORS);
            PROCESS_MITIGATION_BINARY_SIGNATURE_POLICY images{};
            images.MicrosoftSignedOnly = 1;
            if (!SetProcessMitigationPolicy(ProcessSignaturePolicy, &images, sizeof(images)))
                throw std::runtime_error("player.windowsMicrosoftSignedOnly is unavailable");
        }
        // A relative camera uses the physical letter keys. Keep IME composition
        // out of this GLFW window without switching keyboard layouts system-wide.
        if (relativeMouse_)
            ImmAssociateContext(glfwGetWin32Window(w), nullptr);
        mouse_.setup(w, relativeMouse_);
        glfwSetKeyCallback(w,[](GLFWwindow* window,int key,int,int action,int){
            if (action==GLFW_REPEAT) return;
            if (owner(window).controls_.key(key,action==GLFW_PRESS)) return;
            const auto k=keyName(key);
#ifdef IFSCAPE_DEV
            if (auto* panel=app(window).playtest();panel && panel->key(k,action==GLFW_PRESS)) return;
#endif
            if (key == GLFW_KEY_ESCAPE && action == GLFW_PRESS)
                owner(window).mouse_.release();
            if (!k.empty()) app(window).context().input.physicalKey(k,key,action==GLFW_PRESS);
        });
        glfwSetCursorPosCallback(w,move);
        if (!SetWindowSubclass(glfwGetWin32Window(w),buttonPosition,1,reinterpret_cast<DWORD_PTR>(w)))
            throw std::runtime_error("cannot install mouse event callback");
        glfwSetMouseButtonCallback(w,[](GLFWwindow* window,int button,int action,int){
            if (button<0 || button>2) return;
            const auto* name=button==0?"LEFT":button==1?"RIGHT":"MIDDLE";
            auto& mouse = owner(window).mouse_;
#ifdef IFSCAPE_DEV
            if (auto* panel=app(window).playtest(); panel && (!mouse.captured() || panel->opened()) &&
                panel->button(name,action==GLFW_PRESS)) return;
#endif
            if (button == GLFW_MOUSE_BUTTON_LEFT && action == GLFW_PRESS && app(window).acceptsGamepads() &&
                glfwGetWindowAttrib(window, GLFW_FOCUSED) && mouse.resumeOnClick())
                return;
            auto& input = app(window).context().input;
            mouse.sample(window, input);
            input.button(name,action==GLFW_PRESS);
        });
        glfwSetScrollCallback(w,[](GLFWwindow* window,double,double dy){
#ifdef IFSCAPE_DEV
            if (auto* panel=app(window).playtest();panel && panel->opened()) return;
#endif
            app(window).context().input.scroll(float(dy));
        });
        glfwSetWindowFocusCallback(w,[](GLFWwindow* window,int focused){
            if (!focused) {
                auto& mouse = owner(window).mouse_;
                mouse.release();
                mouse.poll(window, app(window).context().input, false);
#ifdef IFSCAPE_DEV
                if (auto* panel=app(window).playtest()) panel->blur();
#endif
                app(window).context().input.clear();
            }
        });
        glfwSetFramebufferSizeCallback(w,[](GLFWwindow* window,int fw,int fh){app(window).setViewport(fw,fh);});
        int fw,fh; glfwGetFramebufferSize(w,&fw,&fh); runtime.setViewport(fw,fh);
        // Compile the first scene and set up the swap chain before starting
        // the simulation clock. No hidden controls or replay ticks here.
        if (!hidden) {
            const bool warm = direct_ && runtime.active() && fw > 0 && fh > 0;
            if (warm)
                runtime.realtime(0);
            glfwShowWindow(w);
            if (warm)
                direct_->present(smooth3D_);
        }
        if (hidden) makeTimer();
        runtime.activateAudio(hidden);
#ifndef IFSCAPE_RELEASE
        live.ready();
#endif
        double last=glfwGetTime();
        double deadline=last;
        Gamepads pads;
#ifdef IFSCAPE_DEV
        bool presented = false;
#endif
        while (!glfwWindowShouldClose(w) && runtime.active()) {
            if (direct_ && smooth3D_ && !hidden && !glfwGetWindowAttrib(w, GLFW_ICONIFIED))
                direct_->waitForFrame();
            glfwPollEvents();
#ifndef IFSCAPE_RELEASE
            live.poll(runtime);
            if (!runtime.active()) break;
#ifdef IFSCAPE_DEV
            if (live.takeShowRequest()) {
                if (hidden) {
                    hidden = false;
                    int width, height;
                    glfwGetWindowSize(w, &width, &height);
                    fitWorkarea(width, height);
                    glfwSetWindowAttrib(w, GLFW_DECORATED, GLFW_TRUE);
                    glfwSetWindowSize(w, width, height);
                    if (!direct_)
                        glfwSwapInterval(1);
                    runtime.reveal();
                    glfwShowWindow(w);
                }
                if (glfwGetWindowAttrib(w, GLFW_ICONIFIED))
                    glfwRestoreWindow(w);
                glfwFocusWindow(w);
                last = glfwGetTime();
            }
            if (hidden && presented && live.waitForCommand(runtime)) {
                last = deadline = glfwGetTime();
                continue;
            }
            presented = true;
#endif
#endif
            const bool minimized = glfwGetWindowAttrib(w,GLFW_ICONIFIED) != 0;
            mouse_.poll(w, runtime.context().input, !hidden && !minimized && runtime.acceptsGamepads());
            if (minimized) {
                pads.suspend();
                glfwWaitEventsTimeout(.2);
                last=glfwGetTime();
                continue;
            }
            if (!hidden && runtime.acceptsGamepads() && glfwGetWindowAttrib(w,GLFW_FOCUSED))
                pads.poll(runtime.context().input,glfwGamepads<GLFWgamepadstate>(glfwGetGamepadState));
            else pads.suspend();
            controls_.beforeFrame(w,runtime);
            const double now=glfwGetTime();
            runtime.realtime(now-last);
            controls_.afterFrame(w,runtime);
            last=now;
            if (direct_) {
                if (!hidden)
                    direct_->present(smooth3D_);
            } else
                glfwSwapBuffers(w);
            if (hidden) {
                deadline=std::max(deadline+FixedClock::period,now);
                waitUntil(deadline);
            }
        }
    }
};
#ifndef IFSCAPE_RELEASE
int launch(const Args& args,const Json& script) {
    const auto module=moduleDirectory();
    const auto local=localPaths(module);
    const Paths paths{module/"data",args.project,args.engine,local.saves};
    Window window;
    const bool scripted=!args.script.empty();
    GraphicsFactory renderer;
    if (!args.headless) {
        window.open(readJsonFile(paths.resolve("game.json")), scripted || args.hidden, local.photos,
                    !args.renderer.empty() ? args.renderer
                    : scripted             ? script.value("windowsRenderer", "")
                                           : "");
        renderer = window.graphics();
    }
#ifdef IFSCAPE_DEV
    Runtime runtime(paths,renderer,true);
#else
    Runtime runtime(paths,renderer,scripted||!args.control.empty()||!args.record.empty());
#endif
    if (window.handle && (!scripted || script.contains("pace"))) window.prepareOutput(runtime);
    if (scripted) {
        Json result=script.contains("pace")?window.pace(runtime,script,args.output):runtime.replay(script,args.output);
        runtime.stop();
        auto released=runtime.released();
        released["gpuObjects"] = window.liveGpu();
        result["released"]=released;
        if (window.liveGpu() || Assets::liveFiles() || Sound::liveDecodedBytes() || Script::liveCount() ||
            Script::liveBytes()) {
            result["ok"]=false; result["errors"].push_back("resources retained after stop");
        }
        if (!args.report.empty()) writeJsonFile(args.report,result);
        else std::printf("%s\n",result.dump().c_str());
        return result.at("ok").get<bool>() ? 0 : 1;
    }
    runtime.saveRecovery([&] {
        return chooseSaveFolder(glfwGetWin32Window(window.handle),
            L"存档写入失败。为本局选择备用存档根目录，取消将仅保留在本局内存中。");
    });
    runtime.start();
    if (!args.record.empty()) runtime.beginRecording();
#ifdef IFSCAPE_DEV
    runtime.develop(createPlaytestIO(glfwGetWin32Window(window.handle),local.feedback));
    if (!args.feedback.empty()) {
        if (!utf8(args.feedback).ends_with(".iffeedback.json") || fs::file_size(args.feedback)>playtest_io::maxBytes)
            throw std::invalid_argument("请选择不超过 48 MiB 的 .iffeedback.json");
        const auto bytes=readBytes(args.feedback);
        runtime.playtest()->load({bytes.begin(),bytes.end()});
    }
#endif
    if (args.paused) runtime.control({{"op","pause"},{"value",true}});
    Live live(args.control);
#ifdef IFSCAPE_DEV
    if (args.hidden && args.record.empty())
        live.allowInputPreview();
#endif
    window.run(runtime,live,args.hidden);
    if (!args.record.empty()) {
        if (fs::exists(args.record)) throw std::runtime_error("recording destination already exists");
        writeJsonFile(args.record,runtime.recording());
    }
    runtime.stop();
    live.finished(runtime, window.liveGpu());
    return 0;
}
#else
int launch() {
    const auto module=moduleDirectory();
    const auto local=localPaths(module);
    Paths paths{module/"data",{},{},local.saves};
    Window window;
    window.open(readJsonFile(paths.resolve("game.json")),false,local.photos);
    Runtime runtime(paths, window.graphics(), false);
    window.prepareOutput(runtime);
    runtime.saveRecovery([&] {
        return chooseSaveFolder(glfwGetWin32Window(window.handle),
            L"存档写入失败。为本局选择备用存档根目录，取消将仅保留在本局内存中。");
    });
    runtime.start();
    window.run(runtime);
    runtime.stop();
    return 0;
}
#endif
} // namespace
} // namespace ifscape

int WINAPI wWinMain(HINSTANCE,HINSTANCE,PWSTR options,int) {
    using namespace ifscape;
    try {
#ifndef IFSCAPE_RELEASE
        Args args;
        Json script;
        if (!args.script.empty()) {
            // A conflicting report is itself unsafe for writing diagnostics.
            try { script=readReplay(args.script,args.report,args.output); }
            catch (const std::exception& e) {
                std::fprintf(stderr,"[ifscape] %s\n",e.what());
                return 2;
            }
        }
        try { return launch(args,script); }
        catch (const std::exception& e) {
            if (!args.control.empty()) {
                writeJsonFile(args.control/"failed.json",{{"ok",false},{"errors",{e.what()}}});
                return 2;
            }
            if (args.script.empty()) throw;
            if (!args.report.empty()) writeJsonFile(args.report,{{"ok",false},{"errors",{e.what()}}});
            return 2;
        }
#else
        if (options && *options) return 2;
        return launch();
#endif
    } catch (const std::exception& e) {
        const auto text=pathFromUtf8(e.what()).wstring();
        MessageBoxW(nullptr,text.c_str(),L"Ifscape Engine",MB_OK|MB_ICONERROR);
        return 2;
    }
}
