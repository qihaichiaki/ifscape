#include "runtime/runtime.hpp"
#include "runtime/gamepads.hpp"
#ifdef IFSCAPE_DEV
#include <ifscape/input_track.hpp>
#endif
#ifndef IFSCAPE_RELEASE
#include "replay/paced_replay.hpp"
#endif
#include "rendering/gl.hpp"
#include <emscripten.h>
#include <emscripten/html5.h>
#include <stdexcept>

using namespace ifscape;
namespace {
std::unique_ptr<Runtime> runtime;
Gamepads pads;
EM_JS(void,readGamepads,(void* target,int limit),{
    let devices;
    try {
        if (!navigator.getGamepads) return;
        devices=navigator.getGamepads();
    } catch (_) { return; } // Permissions Policy or an unavailable device API.
    for (let i=0;i<Math.min(limit,devices.length);++i) {
        const device=devices[i];
        if (!device || !device.connected || device.mapping!=='standard') continue;
        const base=(target>>>2)+i*8;
        let mask=0;
        for (let j=0;j<Math.min(17,device.buttons.length);++j)
            if (device.buttons[j].pressed) mask|=1<<j;
        HEAPU32[base]=1;
        HEAPU32[base+1]=mask;
        for (let j=0;j<4;++j) HEAPF32[base+2+j]=device.axes[j] || 0;
        for (let j=6;j<8;++j) HEAPF32[base+j]=device.buttons[j]?device.buttons[j].value:0;
    }
});
Gamepads::Devices webGamepads() {
    static_assert(sizeof(Gamepads::Raw)==32 && offsetof(Gamepads::Raw,lx)==8);
    Gamepads::Devices result{};
    readGamepads(result.data(),int(result.size()));
    return result;
}
double last{};
#ifndef IFSCAPE_RELEASE
bool testing=false;
std::unique_ptr<PacedReplay> playback;
double playbackTime{};
std::string output;
Json commandJson(const char* text) {
    return text?Json::parse(text):readJsonFile("/tmp/ifscape-command.json");
}
#endif
void resize() {
    int width{},height{};
    emscripten_get_canvas_element_size("#canvas",&width,&height);
    runtime->setViewport(width,height);
}
#ifndef IFSCAPE_RELEASE
void ready() {
    if (playback) throw std::invalid_argument("paced replay in progress");
    if (!runtime->active()) { runtime->start(); resize(); }
}
void clearPlayback() {
    // A muted test device, pending script and capture buffers never carry
    // over into the next control request, including an interrupted run.
    playback.reset();
    runtime=std::make_unique<Runtime>(Paths{"/data"},render::createRenderer,true);
}
Json finishTest(Json report) {
    runtime->stop();
    auto released=runtime->released();
    released["gpuObjects"]=render::liveObjects;
    report["released"]=released;
    if (render::liveObjects || Assets::liveFiles() || Sound::liveDecodedBytes() ||
        Script::liveCount() || Script::liveBytes()) {
        report["ok"]=false;
        report["errors"].push_back("resources retained after stop");
    }
    last=0;
    return report;
}
#endif
void error(const char* text) { EM_ASM({ Module.fail(UTF8ToString($0)); },text); }
#ifndef IFSCAPE_RELEASE
template<class Fn> const char* respond(Fn fn) {
    try { output=fn().dump(); }
    catch (const std::exception& e) {
        output=Json{{"ok",false},{"errors",Json::array({e.what()})}}.dump(-1,' ',false,Json::error_handler_t::replace);
    }
    return output.c_str();
}
#endif
EM_BOOL frame(double now,void*) {
    try {
        if (runtime->active()) {
            resize();
            static_cast<Sound&>(runtime->context().audio).pumpPreparation();
            if (runtime->acceptsGamepads() && EM_ASM_INT({return !document.hidden && document.hasFocus();}))
                pads.poll(runtime->context().input,webGamepads());
            else pads.suspend();
            runtime->realtime(last==0?0:std::min(.15,(now-last)*.001));
        }
        last=now;
        return EM_TRUE;
    } catch (const std::exception& e) { error(e.what()); return EM_FALSE; }
}
} // namespace

extern "C" {
#ifndef IFSCAPE_RELEASE
EMSCRIPTEN_KEEPALIVE const char* ifscape_inspect() {
    return respond([]{ ready(); return runtime->inspect(); });
}
EMSCRIPTEN_KEEPALIVE const char* ifscape_recording() {
    return respond([]{ return runtime->recording(); });
}
EMSCRIPTEN_KEEPALIVE const char* ifscape_stop() {
    return respond([]{
        if (playback) clearPlayback();
#ifdef IFSCAPE_DEV
        runtime->endDevelop();
#endif
        runtime->stop();
        auto released=runtime->released();
        released["gpuObjects"]=render::liveObjects;
        return released;
    });
}
EMSCRIPTEN_KEEPALIVE const char* ifscape_run(const char* script) {
    return respond([&]{
        if (playback) throw std::invalid_argument("paced replay in progress");
        const auto commands=commandJson(script);
        resize();
        if (!testing) {
            // A console replay on the ordinary player must not save test progress
            // or replace the current session. The current game redraws on return.
            Runtime sandbox(Paths{"/data"},render::createRenderer,true);
            int width{},height{};
            emscripten_get_canvas_element_size("#canvas",&width,&height);
            sandbox.setViewport(width,height);
            auto report=sandbox.replay(commands,{});
            sandbox.stop();
            if (runtime->active()) runtime->present();
            last=0;
            return report;
        }
        return finishTest(runtime->replay(commands,{}));
    });
}
EMSCRIPTEN_KEEPALIVE const char* ifscape_control(const char* command) {
    return respond([&]{
        auto op=commandJson(command);
        if (playback) {
            if (op.value("op","")!="paceFrame") throw std::invalid_argument("paced replay in progress");
            const double now=emscripten_get_now();
            const bool more=playback->frame((now-playbackTime)*.001);
            playbackTime=now;
            if (more) return Json{{"pending",true}};
            auto result=playback->finish();
            auto report=finishTest(std::move(result));
            clearPlayback();
            return report;
        }
        if (testing && op.value("op","")=="pace") {
            if (runtime->active()) throw std::invalid_argument("stop the current test before paced playback");
            clearPlayback();
            resize();
            playback=std::make_unique<PacedReplay>(*runtime,std::move(op.at("script")),fs::path{});
            playbackTime=emscripten_get_now();
            return Json{{"pending",true}};
        }
        ready(); resize();
#ifdef IFSCAPE_DEV
        // Studio still sends input and advances the fixed-step simulation on
        // intermediate ticks. Only its test mount may defer the game draw.
        const bool deferPreview=testing && op.value("deferPreview",false);
        if (testing && op.value("op","")=="observe") return runtime->observe(op);
        if (testing && op.value("op","")=="primeInput") {
            if (!runtime->active() || runtime->context().frame)
                throw std::invalid_argument("prime input only on a fresh test scene");
            const InputTrack preview(op.at("recording"));
            runtime->context().input=preview.input();
            return Json{{"ok",true}};
        }
        if (testing && op.value("op","")=="replayTo") {
            auto result=runtime->replay(op.at("script"),{},op.value("mounted",false)
                   ? Runtime::ReplayMedia::mounted : Runtime::ReplayMedia::fresh);
            if (runtime->active() && !deferPreview) {
                runtime->present();
                if (result.contains("final"))
                    runtime->renderStats(result.at("final"));
            }
            return result;
        }
        // Only the focused Studio viewport opts in. Inject the normalized
        // states before its final advance, returning them for Studio's trace.
        auto padSteps=Json::array();
        if (testing && op.value("sampleGamepads",false)) {
            auto& steps=op.at("steps");
            if (!steps.is_array() || steps.empty() || steps.back().at("op")!="advance")
                throw std::invalid_argument("gamepad sampling requires a final advance");
            pads.poll(runtime->context().input,webGamepads(),&padSteps);
            if (!padSteps.empty()) steps.insert(steps.end()-1,padSteps.begin(),padSteps.end());
        }
#endif
        auto inspection = Runtime::Inspection::full;
#ifdef IFSCAPE_DEV
        if (testing && op.value("studioPlayback", false) && op.contains("steps"))
            inspection = Runtime::Inspection::progress;
#endif
        auto report = runtime->control(op, {}, inspection);
        bool present=testing && runtime->active() && op.value("op","")!="capture";
#ifdef IFSCAPE_DEV
        if (!padSteps.empty()) report["padSteps"]=std::move(padSteps);
        if (deferPreview && op.contains("steps")) present=false;
#endif
        if (present) {
            try {
                runtime->present();
#ifdef IFSCAPE_DEV
                if (report.contains("final"))
                    runtime->renderStats(report.at("final"));
#endif
            } catch (const std::exception& e) {
                // Rendering follows the transaction. Keep the commit flag so
                // the Web mount cannot revert underneath an accepted session.
                report["ok"]=false;
                report["errors"].push_back(e.what());
                report["final"]=runtime->inspect();
            }
        }
        last=0;
        return report;
    });
}
#endif
EMSCRIPTEN_KEEPALIVE void player_input(int kind,const char* key,double a,double b,double c) {
#ifndef IFSCAPE_RELEASE
    if (playback) return;
#endif
    if (!runtime || !runtime->active()) return;
    try {
        auto& input=runtime->context().input;
        if (kind==0) {
            if (a) runtime->activateAudio();
#ifdef IFSCAPE_DEV
            if (auto* panel=runtime->playtest();panel && panel->key(key,a!=0)) return;
#endif
            input.physicalKey(key,int(b),a!=0);
        } else if (kind==1) {
            resize();
            const auto pos=runtime->pointer(Vec2(a,b));
#ifdef IFSCAPE_DEV
            auto* panel=runtime->playtest();
            if (!panel || !panel->move(pos)) input.move(pos);
            if (key[0] && panel && panel->button(key,c!=0)) return;
#else
            input.move(pos);
#endif
            if (c) runtime->activateAudio();
            if (key[0]) input.button(key,c!=0);
        } else if (kind==2) {
            pads.suspend();
#ifdef IFSCAPE_DEV
            if (auto* panel=runtime->playtest()) panel->blur();
#endif
            input.clear();
        } else if (kind==3) {
#ifdef IFSCAPE_DEV
            if (auto* panel=runtime->playtest();panel && panel->opened()) return;
#endif
            input.scroll(float(a));
        }
    } catch (const std::exception& e) { error(e.what()); }
}
} // extern C

int main() {
    try {
        EmscriptenWebGLContextAttributes attributes;
        emscripten_webgl_init_context_attributes(&attributes);
        attributes.majorVersion=2;
        attributes.minorVersion=0;
        attributes.alpha=false;
        attributes.antialias=true;
        attributes.depth=true;
        attributes.preserveDrawingBuffer=true;
        const auto gl=emscripten_webgl_create_context("#canvas",&attributes);
        if (gl<=0 || emscripten_webgl_make_context_current(gl)!=EMSCRIPTEN_RESULT_SUCCESS)
            throw std::runtime_error("WebGL 2 unavailable");
#ifndef IFSCAPE_RELEASE
        testing=EM_ASM_INT({ return Module.testing?1:0; })!=0;
        const bool recording=!testing && EM_ASM_INT({ return Module.recording?1:0; })!=0;
#ifdef IFSCAPE_DEV
        runtime=std::make_unique<Runtime>(Paths{"/data"},render::createRenderer,true);
#else
        runtime=std::make_unique<Runtime>(Paths{"/data"},render::createRenderer,testing||recording);
#endif
        resize();
        if (!testing) {
            runtime->start();
            runtime->prepareAudio();
            if (recording) runtime->beginRecording();
#ifdef IFSCAPE_DEV
            runtime->develop(createPlaytestIO(nullptr,{}));
            if (EM_ASM_INT({return new URLSearchParams(location.search).get('paused')==='1' ? 1:0;}))
                runtime->control({{"op","pause"},{"value",true}});
#endif
            runtime->present();
            emscripten_request_animation_frame_loop(frame,nullptr);
        }
        EM_ASM({ Module.bindPlayer(); });
#else
        // Mount exactly the verified launch bundle. Keep the filesystem,
        // module and callbacks private to this instance.
        EM_ASM({
            Module.files.forEach((data,name) => {
                var path='/data/'+name;
                FS.mkdirTree(path.substring(0,path.lastIndexOf('/')));
                FS.writeFile(path, data, {canOwn : true});
            });
            Module.files.clear();
        });
        runtime=std::make_unique<Runtime>(Paths{"/data"},render::createRenderer,false);
        resize();
        runtime->start();
        runtime->prepareAudio();
        runtime->present();
        static char key[16];
        EM_ASM({
            var address=$0;
            Module.bindPlayer(function(kind,name,a,b,c) {
                stringToUTF8(name || "",address,16);
                _player_input(kind,address,a || 0,b || 0,c || 0);
            });
        },key);
        emscripten_request_animation_frame_loop(frame,nullptr);
#endif
        return 0;
    } catch (const std::exception& e) { error(e.what()); return 1; }
}
