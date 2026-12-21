#include "paced_replay.hpp"
#include "frame_report.hpp"
#include "navigation/offline.hpp"
#include "runtime/gamepads.hpp"
#ifndef __EMSCRIPTEN__
#include "wave.hpp"
#include <deque>
#include <future>
#include <thread>
#endif
#include <algorithm>
#include <chrono>
#include <cmath>
#include <exception>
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
    int count = 0;
    for (const auto* key : {"eq", "eqPath", "ne", "lt", "lte", "gt", "gte", "near", "exists"})
        count += op.contains(key);
    if (count != 1)
        throw std::invalid_argument("assert needs exactly one comparator");
    const auto path=op.at("path").get<std::string>();
    if (!path.starts_with("/"))
        throw std::invalid_argument("assert path needs a JSON Pointer starting with /");
    const Json::json_pointer ptr(path);
    const bool found=state.contains(ptr);
    result={{"path",path},{"frame",state.at("frame")},{"found",found},{"expected",op}};
    const Json missing;
    const Json& actual = found ? state.at(ptr) : missing;
    result["actual"] = actual;
    if (op.contains("eqPath")) {
        const auto& reference = op.at("eqPath").get_ref<const std::string&>();
        if (!reference.starts_with("/"))
            throw std::invalid_argument("assert eqPath needs a JSON Pointer starting with /");
        const Json::json_pointer target(reference);
        const bool present = state.contains(target);
        result["expectedFound"] = present;
        if (!present)
            return false;
        const auto& expected = state.at(target);
        if (found && actual == expected)
            return true;
        result["expectedValue"] = expected;
        return false;
    }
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
void publishCapture(Json& item,const Bytes& png,const fs::path& output) {
    if (png.empty()) throw std::runtime_error("empty framebuffer capture");
    item["bytes"]=png.size();
#ifdef __EMSCRIPTEN__
    item["dataUrl"]=pngUrl(png);
#else
    const auto file=output/(item.at("name").get<std::string>()+".png");
    writeBytes(file,png);
    item["file"]=utf8(file);
#endif
}
} // namespace

// A sparse study should only pay to render ticks leading up to its images.
// Store one endpoint per capture. Overlapping windows share draws, including
// across taps and pauses, without changing simulation, audio or input steps.
struct RenderHistory {
    std::vector<uint64_t> targets;
    size_t index{};
    uint64_t tick{}, draws{}, previous{};
    float endpoint{-1};
    size_t step{};
#ifndef __EMSCRIPTEN__
    // Only copied RGBA buffers go to workers. File I/O and the report
    // stay ordered on the replay thread, even across a scene reset.
    struct Capture {
        size_t step;
        uint64_t bytes;
        Json item;
        std::future<Bytes> png;
    };
    std::deque<Capture> queue;
    uint64_t buffered{};
    static constexpr uint64_t budget = 64ull * 1024 * 1024;
    const unsigned workers = std::clamp(std::thread::hardware_concurrency(), 1u, 9u) - 1;
    void flush(Json& report, const fs::path& output, uint64_t reserve = 0) {
        while (!queue.empty() && (!reserve || queue.size() >= workers || buffered + reserve > budget)) {
            auto& frame = queue.front();
            try {
                publishCapture(frame.item, frame.png.get(), output);
                report["captures"].push_back(std::move(frame.item));
            } catch (...) {
                step = frame.step;
                queue.clear();
                throw;
            }
            buffered -= frame.bytes;
            queue.pop_front();
        }
    }
#endif
    explicit RenderHistory(const Json& script) : previous(count(script, "renderHistory")) {
        if (previous < 1 || previous > 32 || script.contains("pace"))
            throw std::invalid_argument("use 1..32 renderHistory ticks with an unpaced replay");
        uint64_t end = 0;
        bool paused = false;
        for (const auto& step : script.at("steps")) {
            const auto op = step.at("op").get<std::string>();
            if (op == "pause")
                paused = step.at("value");
            else if (op == "tap")
                end += 2;
            else if (op == "step" || (op == "advance" && !paused))
                end += count(step, "frames");
            else if (op == "capture") {
                if (step.contains("subframe"))
                    endpoint = 1;
                targets.push_back(end);
            } else if (op == "benchmark")
                throw std::invalid_argument("cannot benchmark with renderHistory");
        }
        if (targets.empty())
            throw std::invalid_argument("renderHistory requires a capture");
    }
    bool warm() {
        while (index < targets.size() && targets[index] < tick)
            ++index;
        if (index == targets.size() || targets[index] == tick || targets[index] - tick > previous)
            return false;
        ++draws;
        return true;
    }
};

// Only explicit offline replays advance the native mixer here. Keep the
// accumulator outside the session so resets cannot erase earlier peaks.
struct OfflineMix {
#ifndef __EMSCRIPTEN__
    replay::WaveWriter wave;
#endif
    static constexpr size_t frames=Sound::rate/60;
    std::array<float,2> peaks{};
    std::array<uint64_t,2> peakTicks{};
    uint64_t ticks{},clippedSamples{},clippedTicks{};
    Json overloads=Json::array();

    void sample(Sound& sound) {
        std::array<float,frames*2> pcm;
        const auto levels=sound.mix(pcm.data(),frames);
#ifndef __EMSCRIPTEN__
        wave.append(pcm);
#endif
        ++ticks;
        for (size_t n=0;n<2;++n) if (levels.peaks[n]>peaks[n]) {
            peaks[n]=levels.peaks[n];
            peakTicks[n]=ticks;
        }
        if (!levels.clippedSamples) return;
        clippedSamples+=levels.clippedSamples;
        ++clippedTicks;
        if (overloads.size()<16)
            overloads.push_back({{"tick",ticks},{"channelPeaks",levels.peaks},
                                 {"clippedSamples",levels.clippedSamples}});
    }
    Json result() const {
        return {{"sampleRate",Sound::rate},{"ticks",ticks},{"mixedFrames",ticks*frames},
                {"channelPeaks",peaks},{"peakTicks",peakTicks},{"clippedSamples",clippedSamples},
                {"clippedTicks",clippedTicks},{"overloads",overloads},
                {"truncated",clippedTicks>overloads.size()}};
    }
};

Json Runtime::benchmark(int frames, int warmup, bool render, Json* trace) {
    if (frames<1 || warmup<0 || paused_) throw std::invalid_argument("benchmark requires positive frames and active simulation");
#ifdef __EMSCRIPTEN__
    if (trace)
        throw std::invalid_argument("render profiling requires a native player");
#endif
    if (trace && (!render || frames > 12000))
        throw std::invalid_argument("frame profiling requires 1..12000 rendered frames");
    std::vector<diagnostics::FrameRecord> records(trace ? frames : 0);
    std::map<uint32_t, std::string> scenes;
    auto run = [&](diagnostics::FrameRecord* record, Clock::time_point start) {
        if (!active())
            throw std::runtime_error("player exited during benchmark");
        tick();
        if (record) {
            record->update = std::chrono::duration<double, std::milli>(Clock::now() - start).count();
            present(true, &record->render);
            record->frame = context().frame;
            record->generation = generation_;
            record->draws = live_->graphics->drawCalls();
            scenes.try_emplace(generation_, live_->scene);
        } else if (render)
            present(true);
    };
    diagnostics::FrameRecord discard;
    for (int i = 0; i < warmup; ++i)
        run(trace ? &discard : nullptr, Clock::now());
    std::vector<double> samples;
    samples.reserve(frames);
    const auto begin=Clock::now();
    for (int i=0;i<frames;++i) {
        const auto t=Clock::now();
        run(trace ? &records[i] : nullptr, t);
        samples.push_back(std::chrono::duration<double,std::milli>(Clock::now()-t).count());
        if (trace)
            records[i].elapsed = samples.back();
    }
    const double total=std::chrono::duration<double,std::milli>(Clock::now()-begin).count();
    if (trace)
        *trace = diagnostics::frameReport(records, scenes);
    std::sort(samples.begin(),samples.end());
    const auto percentile=[&](double p){return samples[size_t(std::ceil(p*frames))-1];};
    return {{"frames",frames},{"warmup",warmup},{"render",render},{"totalMs",total},{"meanMs",total/frames},
            {"p50Ms",percentile(.50)},{"p95Ms",percentile(.95)},{"p99Ms",percentile(.99)},
            {"maxMs",samples.back()},{"fps",total>0?frames*1000./total:0}};
}
void Runtime::apply(const Json& step, Json& report, const fs::path& output, StepTrace* trace, PendingFrames* pending,
                    OfflineMix* mix, RenderHistory* history) {
    const auto op=step.at("op").get<std::string>();
    auto& c=context();
    // A player may quit early. Never label a shorter run as the requested tick.
    if ((op=="snapshot" || op=="capture") && step.contains("atTick")) {
        const auto target=count(step,"atTick");
        if (!replayTimeline_ || replayTimeline_->ticks!=uint64_t(target))
            throw std::invalid_argument("sample did not reach replay tick "+std::to_string(target));
    }
    const auto advance=[&] {
        if (!active()) return;
        if (history && history->tick == 0 && history->warm())
            drawGameOnly(true, false, history->endpoint);
        tick();
        if (mix) mix->sample(live_->sound);
        if (trace) trace->sample(*this,generation_);
        if (history) {
            ++history->tick;
            if (history->warm())
                drawGameOnly(true, false, history->endpoint);
        }
    };
    if (op=="inspect") {
        return;
    } else if (op == "navBake3D") {
        if (report.contains("navigation"))
            throw std::invalid_argument("one navigation bake per replay");
        auto nav = navigation::offline(c.world, step);
        nav["frame"] = c.frame;
        nav["scene"] = live_->scene;
        report["navigation"] = std::move(nav);
    } else if (op == "quit") {
        c.quit();
    } else if (op == "key") {
        c.input.key(step.at("key").get<std::string>(),step.at("down"));
    } else if (op == "pad") {
        Gamepads::replay(c.input,step);
    } else if (op == "clear") {
        c.input.clear();
    } else if (op == "mouse") {
        c.input.move({step.at("x").get<float>(),step.at("y").get<float>()});
        if (step.contains("button")) c.input.button(step.at("button").get<std::string>(),step.at("down"));
        c.input.scroll(step.value("wheel",0.f));
    } else if (op == "tap") {
        const auto key=step.at("key").get<std::string>();
        c.input.key(key,true); advance(); context().input.key(key,false); advance();
    } else if (op == "advance" || op == "step") {
        const auto frames=count(step,"frames");
        if (!paused_ || op=="step") for (int i=0;i<frames && active();++i) advance();
    } else if (op == "reset") {
        reset();
    } else if (op == "reload" || op == "reloadData") {
        const auto started=Clock::now();
        auto& result=report["reload"]=Json{{"op",op},{"accepted",false}};
        replace(live_->scene,c.seed,op=="reloadData"?live_.get():nullptr,&result,c.arrival());
        result["accepted"]=true;
        result["elapsedMs"]=std::chrono::duration<double,std::milli>(Clock::now()-started).count();
    } else if (op == "scene") {
        replace(step.at("path").get<std::string>(),c.seed,nullptr,nullptr,step.value("arrival",Json::object()));
    } else if (op == "pause") {
        paused_=step.at("value").get<bool>() || !live_->scriptFault.empty();
#ifdef IFSCAPE_DEV
        if (!paused_ && playtest_ && playtest_->opened()) playtest_->resume();
#endif
    } else if (op == "assert") {
        Json result;
        bool ok=compare(inspect(),step,result);
        result["ok"]=ok;
        report["assertions"].push_back(result);
        if (!ok) {
            report["ok"]=false;
            auto message =
                "assertion failed at frame " + std::to_string(c.frame) + " on " + step.at("path").get<std::string>();
            if (step.contains("eqPath")) {
                if (!result.at("found").get<bool>())
                    message += " (missing)";
                message += " compared with " + step.at("eqPath").get<std::string>();
                if (!result.at("expectedFound").get<bool>())
                    message += " (missing)";
            }
            report["errors"].push_back(message);
        }
    } else if (op == "set") {
        const auto name=step.at("path").get<std::string>();
        if (name.starts_with("/state/")) c.state[Json::json_pointer(name.substr(6))]=step.at("value");
        else if (name.starts_with("/config/")) c.config[Json::json_pointer(name.substr(7))]=step.at("value");
        else throw std::invalid_argument("write only /state/ or /config/");
    } else if (op == "snapshot") {
        report["snapshots"].push_back({{"name",step.value("name","snapshot")},{"frame",c.frame},{"state",inspect()}});
        if (step.contains("atTick")) report["snapshots"].back()["tick"]=step["atTick"];
    } else if (op == "capture") {
        const auto name=step.at("name").get<std::string>();
        float fraction = history ? history->endpoint : -1.f;
        if (step.contains("subframe")) {
            const auto& at = step.at("subframe");
            if (!history || !at.is_number() || at < 0 || at > 1 || step.contains("_surfaces"))
                throw std::invalid_argument("subframe requires renderHistory, a fraction in [0,1] and no surface planes");
            if (!live_->graphics || !live_->graphics->supportsSubframes())
                throw std::invalid_argument("subframe capture requires D3D12");
            fraction = at.get<float>();
        }
        if (!step.value("gameOnly", false))
            present(true, nullptr, history != nullptr || pending != nullptr, fraction);
#if defined(IFSCAPE_DEV) && !defined(__EMSCRIPTEN__)
        else if (step.contains("_surfaces")) {
            if (!live_->graphics || pending)
                throw std::invalid_argument("surface capture requires an offline game view");
            if (history)
                history->flush(report, output);
            captureKey(step);
            const auto& points = step.at("_surfaces");
            if (!points.is_array() || points.size() > 16)
                throw std::invalid_argument("expected up to 16 surface pixels");
            std::vector<std::array<int, 2>> pixels;
            for (const auto& p : points) {
                if (!p.is_array() || p.size() != 2 || !p[0].is_number_integer() || !p[1].is_number_integer() ||
                    p[0] < 0 || p[0] >= width_ || p[1] < 0 || p[1] >= height_)
                    throw std::invalid_argument("surface pixel outside render target");
                pixels.push_back({p[0].get<int>(), p[1].get<int>()});
            }
            live_->graphics->surfaceCapture(
                c, pixels, [&] { drawGameOnly(history != nullptr, true); },
                [&](const Json& layout, std::span<const uint8_t> bytes) {
                    writeJsonFile(output / (name + ".surface.json"), layout);
                    writeBytes(output / (name + ".surface"), bytes);
                });
        }
#endif
        else
            drawGameOnly(history != nullptr || pending != nullptr, true, fraction);
        Json item={{"frame",c.frame},{"name",name}};
        if (step.contains("subframe")) item["subframe"]=fraction;
        if (step.contains("atTick")) item["tick"]=step["atTick"];
        const uint64_t bytes=uint64_t(width_)*height_*4;
        if (pending && bytes<=32*1024*1024-pending->bytes) {
            if (auto encode=live_->graphics->deferPng()) {
                pending->entries.push_back({report["captures"].size(),std::move(encode)});
                pending->bytes+=bytes;
                report["captures"].push_back(std::move(item));
                return;
            }
        }
        if (pending) ++pending->synchronous;
#ifndef __EMSCRIPTEN__
        if (history) {
            if (history->targets.size() > 1 && history->workers && bytes <= history->budget &&
                !step.contains("_surfaces")) {
                history->flush(report, output, bytes);
                if (auto encode = live_->graphics->deferPng()) {
                    auto png = std::async(std::launch::async | std::launch::deferred, std::move(encode));
                    history->queue.push_back({history->step, bytes, std::move(item), std::move(png)});
                    history->buffered += bytes;
                    return;
                }
            }
            history->flush(report, output);
        }
#endif
        publishCapture(item,live_->graphics->capture(),output);
        report["captures"].push_back(std::move(item));
    } else if (op == "benchmark") {
        report["benchmark"] =
            benchmark(count(step, "frames"), step.contains("warmup") ? count(step, "warmup") : 0,
                      step.value("render", false), step.value("profile", false) ? &report["frameProfile"] : nullptr);
    } else
        throw std::invalid_argument("unsupported op: " + op);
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
void Runtime::endTimeline(Json& report) {
    if (!replayTimeline_)
        return;
    report["sessionTicks"] = std::move(replayTimeline_->sessions);
    report["sessionScenes"] = std::move(replayTimeline_->scenes);
    replayTimeline_.reset();
}
Json Runtime::control(const Json& step, const fs::path& output, Inspection inspection) {
    const auto before = generation_;
    bool track = false;
    Json report={{"ok",true},{"errors",Json::array()},{"assertions",Json::array()},
                 {"snapshots",Json::array()},{"captures",Json::array()}};
    try {
        StepTrace collector(step,report);
        auto* trace=collector.enabled()?&collector:nullptr;
        beginCues(step);
        // A drive can cross several rooms, including repeated loads of a
        // room with the same IDs. Batch times are relative to this request.
        track = !replayTimeline_ && step.value("trackSessions", false);
        if (track)
            replayTimeline_.emplace();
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
    if (track)
        endTimeline(report);
    // On intermediate Studio playback frames the client only needs the
    // clock and cues. A scene switch, stop or failure always gets a full
    // inspection, as do ordinary controls, seeks and replay verification.
    if (live_) {
        if (inspection == Inspection::progress && active() && generation_ == before && report.at("ok") == true)
            report["progress"] = {{"frame", context().frame}, {"generation", generation_}};
        else
            report["final"] = inspect();
    }
    return report;
}
std::unique_ptr<StepTrace> Runtime::beginReplay(const Json& script,Json& report,ReplayMedia media) {
    report={{"version",version},{"ok",true},{"assertions",Json::array()},{"errors",Json::array()},
            {"snapshots",Json::array()},{"captures",Json::array()}};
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
    // Count actual transitions, including scene changes from within a tick.
    std::unique_ptr<StepTrace> trace;
    if (script.contains("trace")) trace=std::make_unique<StepTrace>(script,report);
    if (script.value("trackSessions",false)) replayTimeline_.emplace();
    beginCues(script);
    std::optional<uint32_t> seed;
    if (script.contains("seed")) seed=script.at("seed").get<uint32_t>();
    replace(script.value("scene",""),seed,prepared.get(),nullptr,script.value("arrival",Json::object()));
    checkBatch(script.at("steps"));
    if (script.value("mixAudio",false)) {
#ifdef __EMSCRIPTEN__
        throw std::invalid_argument("offline mixing requires the Windows test host");
#else
        if (script.contains("pace") || audioActive_)
            throw std::invalid_argument("offline mixing requires an unpaced replay without an audio device");
        for (const auto& step:script.at("steps"))
            if (step.at("op")=="benchmark") throw std::invalid_argument("cannot benchmark an offline mix");
#endif
    }
    return trace;
}
void Runtime::endReplay(Json& report) {
    endTimeline(report);
    if (!errors_.empty()) {
        report["ok"]=false;
        for (const auto& msg:errors_) report["errors"].push_back(msg);
    }
    endCues(report);
    if (live_) report["final"]=inspect();
}
Json Runtime::replay(const Json& script,const fs::path& output,ReplayMedia media) {
    Json report;
    std::optional<OfflineMix> mix;
    std::optional<RenderHistory> history;
    size_t index=0;
    try {
        auto trace=beginReplay(script,report,media);
        if (script.contains("renderHistory"))
            history.emplace(script);
        if (script.value("mixAudio",false)) mix.emplace();
#ifndef __EMSCRIPTEN__
        if (mix && script.value("_wave",false)) mix->wave.open(output);
#endif
        std::exception_ptr failure;
        try {
            for (const auto& step : script.at("steps")) {
                if (history)
                    history->step = index;
                apply(step, report, output, trace.get(), nullptr, mix ? &*mix : nullptr, history ? &*history : nullptr);
                ++index;
            }
        } catch (...) {
            failure = std::current_exception();
        }
#ifndef __EMSCRIPTEN__
        // A later bad command must not lose already requested frames or
        // conceal an earlier PNG failure.
        if (history)
            history->flush(report, output);
#endif
        if (failure)
            std::rethrow_exception(failure);
        if (history) {
            history->step = index;
            report["renderHistory"] = {{"previous", history->previous}, {"warmupDraws", history->draws}};
        }
#ifndef __EMSCRIPTEN__
        if (mix && script.value("_wave",false)) {
            mix->wave.finish(Sound::rate);
            report["waveComplete"]=true;
        }
        if (report.at("ok")==true && script.contains("_probe")) {
            if (!active() || !live_->graphics || output.empty())
                throw std::runtime_error("probe capture requires an active native graphics host");
            auto& record=report["probe"];
            const auto data=live_->graphics->probe(context(),script.at("_probe"),record);
            if (data.empty()) throw std::runtime_error("renderer does not support HDR probe capture");
            const auto file =
                output / (script.at("_probe").contains("grid") ? "ifscape-probe.irradiance" : "ifscape-probe.rgba16f");
            if (fs::exists(file) || fs::is_symlink(file)) throw std::invalid_argument("probe output exists");
            writeBytes(file,data);
        }
#endif
    } catch (const std::exception& e) {
        report["ok"]=false;
        report["errors"].push_back("step "+std::to_string(history ? history->step : index)+": "+e.what());
    }
    if (mix) report["audioMix"]=mix->result();
    endReplay(report);
    return report;
}

PacedReplay::PacedReplay(Runtime& runtime,Json script,fs::path output)
    : runtime_(runtime),script_(std::move(script)),output_(std::move(output)) {
    try {
        const auto prepare=Clock::now();
        trace_=runtime_.beginReplay(script_,report_,Runtime::ReplayMedia::fresh);
        prepareMs_=std::chrono::duration<double,std::milli>(Clock::now()-prepare).count();
        const auto& span=script_.at("pace");
        first_=count(span,"start");
        last_=count(span,"end");
        if (first_<1 || last_<first_) throw std::invalid_argument("invalid pace interval");
        consume(first_-1);
        if (tick_!=first_-1) throw std::invalid_argument("pace starts beyond replay");
        // Warm up graphics and the muted mixer before starting the wall clock.
        runtime_.present(true, nullptr, true, runtime_.live_->smooth3D ? 1.f : -1.f);
        audioStart_=runtime_.live_->sound.replayVoices();
        runtime_.activateAudio(true);
        knownAssets_=runtime_.live_->assets->stats().at("files");
        generation_=runtime_.generation_;
        observing_=true;
    } catch (const std::exception& e) { fail(e); }
}

void PacedReplay::trackLoads(const char* phase) {
    if (!observing_ || !runtime_.live_) return;
    const auto& assets=*runtime_.live_->assets;
    if (generation_==runtime_.generation_ && knownAssets_.size()==assets.count()) return;
    generation_=runtime_.generation_;
    auto files=assets.stats().at("files");
    for (const auto& [path,size]:files.items()) {
        if (!path.starts_with("assets/") || knownAssets_.contains(path)) continue;
        if (loads_.size()==256) {
            observing_=false;
            loadsTruncated_=true;
            break;
        }
        loads_.push_back({{"file",path},{"bytes",size},{"phase",phase},{"tick",tick_},{"generation",generation_}});
    }
    knownAssets_=std::move(files);
}

void PacedReplay::fail(const std::exception& e) {
    failed_=true;
    report_["ok"]=false;
    report_["errors"].push_back("step "+std::to_string(index_)+": "+e.what());
}

void PacedReplay::consume(int64_t until) {
    // A step can straddle either boundary, including between the two edges
    // of a tap. Never quantize a key to the host's display refresh rate.
    const auto& steps=script_.at("steps");
    while (tick_<until && index_<steps.size()) {
        const auto& step=steps[index_];
        const auto& op=step.at("op");
        if (op=="step" || op=="advance" || op=="tap") {
            if (op=="tap") {
                runtime_.context().input.key(step.at("key").get<std::string>(),tap_==0);
                tap_=1-tap_;
            } else {
                if (!remaining_) remaining_=count(step,"frames");
                if (!runtime_.active() || (runtime_.paused_ && op=="advance")) remaining_=0;
                if (!remaining_) { ++index_; continue; }
                --remaining_;
            }
            if (runtime_.active()) {
                // The new tick can post sounds or replace the session. Age
                // the previous tick's voices first, only before activation.
                if (tick_<first_-1) runtime_.live_->sound.skipReplayTick();
                runtime_.tick();
                ++tick_;
                trackLoads("update");
                if (trace_) trace_->sample(runtime_,runtime_.generation_);
            }
            if (tap_ || remaining_) continue;
        } else {
            if (op=="benchmark") throw std::invalid_argument("benchmark cannot run with pace");
            auto* queue=until>=first_ && until<=last_ ? &frames_ : nullptr;
            runtime_.apply(step,report_,output_,trace_.get(),queue);
            trackLoads("command");
        }
        ++index_;
    }
}

bool PacedReplay::frame(double elapsed) {
    if (failed_ || tick_>=last_) return false;
    try {
        if (!std::isfinite(elapsed) || elapsed<0) throw std::invalid_argument("invalid presentation time");
        elapsed_+=elapsed;
        if (intervals_.size()<120000) intervals_.push_back({elapsed*1000,tick_,advanceMs_,submitMs_});
        const auto before=tick_;
        const auto begin=Clock::now();
        clock_.advance(elapsed,[&] {
            const auto next=tick_+1;
            consume(next);
            if (tick_!=next) throw std::invalid_argument("pace ends beyond replay");
        },[this]{ runtime_.retainPrevious(); },last_-tick_);
        if (tick_==before) ++duplications_;
        else skipped_+=size_t(tick_-before-1);
        const auto draw=Clock::now();
        advanceMs_=std::chrono::duration<double,std::milli>(draw-begin).count();
        runtime_.present(false, nullptr, true, runtime_.live_->smooth3D ? float(clock_.fraction()) : -1.f);
        trackLoads("draw");
        submitMs_=std::chrono::duration<double,std::milli>(Clock::now()-draw).count();
        advanceTotal_+=advanceMs_;
        submitTotal_+=submitMs_;
        const int calls=runtime_.live_->graphics->drawCalls();
        maxCalls_=std::max(maxCalls_,calls);
        calls_+=calls;
#ifdef __EMSCRIPTEN__
        runtime_.live_->sound.sampleMonitor();
#endif
        ++draws_;
    } catch (const std::exception& e) { fail(e); }
    return !failed_ && tick_<last_;
}

Json PacedReplay::finish() {
    std::sort(intervals_.begin(),intervals_.end(),[](const auto& a,const auto& b) {
        return a.milliseconds<b.milliseconds;
    });
    const auto p=[&](double fraction) {
        return intervals_.empty()?0.:intervals_[size_t(std::ceil(fraction*intervals_.size()))-1].milliseconds;
    };
    auto& result=report_["pace"];
    result={{"start",first_},{"end",last_},{"draws",draws_},{"elapsedMs",elapsed_*1000},
            {"prepareMs",prepareMs_},{"loadsTruncated",loadsTruncated_},
            {"deferredCaptures",frames_.entries.size()},{"deferredBytes",frames_.bytes},
            {"synchronousCaptures",frames_.synchronous},
            {"meanAdvanceMs",draws_?advanceTotal_/draws_:0},{"meanSubmitMs",draws_?submitTotal_/draws_:0},
            {"meanDrawCalls",draws_?double(calls_)/draws_:0},{"maxDrawCalls",maxCalls_},
            {"repeatedFrames",duplications_},{"unshownTicks",skipped_},{"droppedSteps",clock_.dropped()},
            {"intervalSamples",intervals_.size()},{"p50Ms",p(.50)},{"p95Ms",p(.95)},{"maxMs",p(1.)}};
    auto& gaps=result["longIntervals"]=Json::array();
    for (auto i=intervals_.rbegin();i!=intervals_.rend() && gaps.size()<8;++i) {
        if (i->milliseconds<=2000*FixedClock::period) break;
        gaps.push_back({{"afterTick",i->afterTick},{"ms",i->milliseconds},
                        {"advanceMs",i->advanceMs},{"submitMs",i->submitMs}});
    }
    result["audioStart"]=std::move(audioStart_);
    if (runtime_.live_) result["audio"]=runtime_.live_->sound.stats();
    observing_=false;
    result["loads"]=std::move(loads_);
    try {
        auto& captures=report_["captures"];
        for (auto& entry:frames_.entries) {
            try {
                publishCapture(captures.at(entry.index),entry.encode(),output_);
                entry.encode={};
            } catch (...) {
                captures.erase(captures.begin()+entry.index,captures.end());
                throw;
            }
        }
        if (!failed_) consume(INT64_MAX);
    } catch (const std::exception& e) { fail(e); }
    runtime_.endReplay(report_);
    return std::move(report_);
}
} // namespace ifscape
