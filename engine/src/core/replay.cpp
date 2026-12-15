#include "runtime.hpp"
#include "step_trace.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <set>
#include <stdexcept>
#include <string_view>

namespace ifscape {
namespace {
using Clock=std::chrono::steady_clock;
std::string captureKey(const Json& step) {
    auto name=step.at("name").get<std::string>();
    if (name.empty() || name.find_first_not_of("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_-")!=std::string::npos)
        throw std::invalid_argument("invalid capture name");
    for (char& c:name) if (c>='a' && c<='z') c-=32;
    if (name=="CON" || name=="PRN" || name=="AUX" || name=="NUL" ||
        (name.size()==4 && (name.starts_with("COM") || name.starts_with("LPT")) && name[3]>='0' && name[3]<='9'))
        throw std::invalid_argument("reserved capture name");
    return name;
}
void checkBatch(const Json& steps) {
    if (!steps.is_array()) throw std::invalid_argument("steps must be an array");
    std::set<std::string> names;
    for (const auto& step:steps) {
        if (step.is_object() && step.contains("op") && step["op"]=="capture" &&
            !names.insert(captureKey(step)).second)
            throw std::invalid_argument("duplicate capture name");
    }
}
bool compare(const Json& state,const Json& op,Json& result) {
    const auto path=op.at("path").get<std::string>();
    const Json::json_pointer ptr(path);
    const bool found=state.contains(ptr);
    result={{"path",path},{"frame",state.at("frame")},{"found",found},{"expected",op}};
    const auto& actual=found?state.at(ptr):Json(nullptr);
    result["actual"]=actual;
    if (op.contains("exists")) return found==op.at("exists").get<bool>();
    if (!found) return false;
    if (op.contains("eq")) return actual==op.at("eq");
    if (op.contains("ne")) return actual!=op.at("ne");
    if (!actual.is_number()) return false;
    const double n=actual.get<double>();
    if (op.contains("near")) return std::abs(n-op.at("near").get<double>())<=op.value("tolerance",0.0);
    if (op.contains("gt")) return n>op.at("gt").get<double>();
    if (op.contains("gte")) return n>=op.at("gte").get<double>();
    if (op.contains("lt")) return n<op.at("lt").get<double>();
    if (op.contains("lte")) return n<=op.at("lte").get<double>();
    throw std::invalid_argument("missing comparison");
}
#if defined(__EMSCRIPTEN__) || defined(IFSCAPE_DEV)
} // namespace
std::string pngUrl(const Bytes& png) {
    static constexpr char digits[]="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string encoded="data:image/png;base64,";
    encoded.reserve(24+(png.size()+2)/3*4);
    for (size_t i=0;i<png.size();i+=3) {
        const unsigned a=png[i],b=i+1<png.size()?png[i+1]:0,c=i+2<png.size()?png[i+2]:0;
        encoded+=digits[a>>2]; encoded+=digits[((a&3)<<4)|(b>>4)];
        encoded+=i+1<png.size()?digits[((b&15)<<2)|(c>>6)]:'=';
        encoded+=i+2<png.size()?digits[c&63]:'=';
    }
    return encoded;
}
namespace {
#endif
int count(const Json& step,const char* key) {
    if (!step.at(key).is_number_integer()) throw std::invalid_argument("integer frame count expected");
    const auto n=step.at(key).get<int64_t>();
    if (n<0 || n>2147483647) throw std::invalid_argument("invalid frame count");
    return int(n);
}
} // namespace

Json Runtime::benchmark(int frames,int warmup,bool render) {
    if (frames<1 || warmup<0 || paused_) throw std::invalid_argument("benchmark requires positive frames and active simulation");
    auto run=[&]{
        if (!active()) throw std::runtime_error("player exited during benchmark");
        tick();
        if (render) present(true);
    };
    for (int i=0;i<warmup;++i) run();
    std::vector<double> samples;
    samples.reserve(frames);
    const auto begin=Clock::now();
    for (int i=0;i<frames;++i) {
        const auto t=Clock::now();
        run();
        samples.push_back(std::chrono::duration<double,std::milli>(Clock::now()-t).count());
    }
    const double total=std::chrono::duration<double,std::milli>(Clock::now()-begin).count();
    std::sort(samples.begin(),samples.end());
    const auto percentile=[&](double p){return samples[size_t(std::ceil(p*frames))-1];};
    return {{"frames",frames},{"warmup",warmup},{"render",render},{"totalMs",total},{"meanMs",total/frames},
            {"p50Ms",percentile(.50)},{"p95Ms",percentile(.95)},{"p99Ms",percentile(.99)},
            {"maxMs",samples.back()},{"fps",total>0?frames*1000./total:0}};
}
void Runtime::apply(const Json& step,Json& report,const fs::path& output,StepTrace* trace) {
    const auto op=step.at("op").get<std::string>();
    auto& c=context();
    const auto advance=[&] {
        if (!active()) return;
        tick();
        if (trace) trace->sample(*this,generation_);
    };
    if (op=="inspect") {
        return;
    } else if (op=="quit") {
        c.quit();
    } else if (op=="key") {
        c.input.key(step.at("key").get<std::string>(),step.at("down"));
    } else if (op=="clear") {
        c.input.clear();
    } else if (op=="mouse") {
        c.input.move({step.at("x").get<float>(),step.at("y").get<float>()});
        if (step.contains("button")) c.input.button(step.at("button").get<std::string>(),step.at("down"));
        c.input.scroll(step.value("wheel",0.f));
    } else if (op=="tap") {
        const auto key=step.at("key").get<std::string>();
        c.input.key(key,true); advance(); context().input.key(key,false); advance();
    } else if (op=="advance" || op=="step") {
        const auto frames=count(step,"frames");
        if (!paused_ || op=="step") for (int i=0;i<frames && active();++i) advance();
    } else if (op=="reset") {
        reset();
    } else if (op=="reload" || op=="reloadData") {
        const auto started=Clock::now();
        auto& result=report["reload"]=Json{{"op",op},{"accepted",false}};
        replace(live_->scene,c.seed,op=="reloadData"?live_.get():nullptr,&result);
        result["accepted"]=true;
        result["elapsedMs"]=std::chrono::duration<double,std::milli>(Clock::now()-started).count();
    } else if (op=="scene") {
        start(step.at("path").get<std::string>(),c.seed);
    } else if (op=="pause") {
        paused_=step.at("value").get<bool>() || !live_->scriptFault.empty();
#ifdef IFSCAPE_DEV
        if (!paused_ && playtest_ && playtest_->opened()) playtest_->resume();
#endif
    } else if (op=="assert") {
        Json result;
        bool ok=compare(inspect(),step,result);
        result["ok"]=ok;
        report["assertions"].push_back(result);
        if (!ok) {
            report["ok"]=false;
            report["errors"].push_back("assertion failed at frame "+std::to_string(c.frame)+" on "+step.at("path").get<std::string>());
        }
    } else if (op=="set") {
        const auto name=step.at("path").get<std::string>();
        if (name.starts_with("/state/")) c.state[Json::json_pointer(name.substr(6))]=step.at("value");
        else if (name.starts_with("/config/")) c.config[Json::json_pointer(name.substr(7))]=step.at("value");
        else throw std::invalid_argument("write only /state/ or /config/");
    } else if (op=="snapshot") {
        report["snapshots"].push_back({{"name",step.value("name","snapshot")},{"frame",c.frame},{"state",inspect()}});
    } else if (op=="capture") {
        const auto name=step.at("name").get<std::string>();
        if (step.value("gameOnly",false)) {
            if (!live_->graphics) throw std::runtime_error("capture needs a renderer");
            submit(false);
            live_->graphics->draw(c,width_,height_,true);
        } else present(true);
        auto png=live_->graphics->capture();
        if (png.empty()) throw std::runtime_error("empty framebuffer capture");
        Json item={{"frame",c.frame},{"name",name},{"bytes",png.size()}};
#ifdef __EMSCRIPTEN__
        item["dataUrl"]=pngUrl(png);
#else
        const auto file=output/(name+".png");
        writeBytes(file,png);
        item["file"]=utf8(file);
#endif
        report["captures"].push_back(std::move(item));
    } else if (op=="benchmark") {
        report["benchmark"]=benchmark(count(step,"frames"),step.contains("warmup")?count(step,"warmup"):0,
                                      step.value("render",false));
    } else throw std::invalid_argument("unsupported op: "+op);
    if (recording_ && (op=="reset" || op=="reload" || op=="reloadData" || op=="scene" || op=="set"))
        recording_->push(step);
}
void Runtime::beginCues(const Json& request) {
    if (!request.value("trackAudio",false)) return;
    audioTrace_.emplace();
    if (live_) live_->sound.trace=&*audioTrace_;
}
void Runtime::endCues(Json& report) {
    if (!audioTrace_) return;
    if (live_) live_->sound.trace=nullptr;
    report["audioEvents"]=std::move(audioTrace_->events);
    report["audioOverflow"]=audioTrace_->overflow;
    audioTrace_.reset();
}
Json Runtime::control(const Json& step,const fs::path& output) {
    Json report={{"ok",true},{"errors",Json::array()},{"assertions",Json::array()},
                 {"snapshots",Json::array()},{"captures",Json::array()}};
    try {
        StepTrace collector(step,report);
        auto* trace=collector.enabled()?&collector:nullptr;
        beginCues(step);
        if (!live_) start();
        if (step.contains("steps")) {
            checkBatch(step.at("steps"));
            for (const auto& command : step.at("steps")) apply(command,report,output,trace);
        } else {
            if (step.at("op")=="capture") captureKey(step);
            apply(step,report,output,trace);
        }
    } catch (const std::exception& e) {
        report["ok"]=false;
        report["errors"].push_back(e.what());
    }
    endCues(report);
    if (live_) report["final"]=inspect();
    return report;
}
Json Runtime::replay(const Json& script,const fs::path& output,ReplayMedia media) {
    Json report={{"version",version},{"ok",true},{"assertions",Json::array()},{"errors",Json::array()},
                 {"snapshots",Json::array()},{"captures",Json::array()}};
    size_t index=0;
    // Only Studio may opt into seeking on a known, unchanged Web mount. A
    // new world, game, physics, script, input, voices and saves are required
    // even here. Copy the same prepared resources as reset() before stop()
    // so the outgoing game's stop hook still runs before the new start.
    std::unique_ptr<Session> prepared;
    if (media==ReplayMedia::mounted) {
        if (active() && !audioActive_ && !recording_ && live_->scriptFault.empty() && !live_->reload &&
            script.contains("scene") && script["scene"]==live_->scene &&
            script.contains("seed") && script["seed"]==live_->ctx.seed &&
            live_->assets->count()==live_->preparedFiles && live_->sound.clipCount()==live_->preloadedClips) {
            prepared=std::make_unique<Session>(paths_,live_.get(),live_->data);
            prepared->preparedFiles=live_->preparedFiles;
            prepared->preloadedClips=live_->preloadedClips;
        }
        report["reusedMedia"]=bool(prepared);
    }
    stop();
    recording_.reset();
    logs_.clear(); errors_.clear(); warnings_.clear();
    clock_.reset(); saves_.clearSandbox(); overlay_=false;
    try {
        // A recorded key can change scene inside a tick. Count the actual
        // transitions rather than inferring them from explicit reset events.
        StepTrace collector(script,report);
        auto* trace=collector.enabled()?&collector:nullptr;
        if (script.value("trackSessions",false)) replayTimeline_.emplace();
        beginCues(script);
        std::optional<uint32_t> seed;
        if (script.contains("seed")) seed=script.at("seed").get<uint32_t>();
        replace(script.value("scene",""),seed,prepared.get());
        prepared.reset();
        checkBatch(script.at("steps"));
        for (const auto& step:script.at("steps")) { apply(step,report,output,trace); ++index; }
    } catch (const std::exception& e) {
        report["ok"]=false;
        report["errors"].push_back("step "+std::to_string(index)+": "+e.what());
    }
    if (replayTimeline_) {
        report["sessionTicks"]=std::move(replayTimeline_->sessions);
        replayTimeline_.reset();
    }
    if (!errors_.empty()) {
        report["ok"]=false;
        for (const auto& msg:errors_) report["errors"].push_back(msg);
    }
    endCues(report);
    if (live_) report["final"]=inspect();
    return report;
}
} // namespace ifscape
