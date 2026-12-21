#pragma once
#include "rendering/graphics.hpp"
#include "animation/rig.hpp"
#include "audio/audio.hpp"
#include "audio/scene.hpp"
#include "physics/physics.hpp"
#include "scene/cell_stream.hpp"
#include "core/timing.hpp"
#ifndef IFSCAPE_RELEASE
#include "replay/recording.hpp"
#endif
#include "scripting/script.hpp"
#ifdef IFSCAPE_DEV
#include "playtest/panel.hpp"
#endif
#include <array>
#include <deque>

namespace ifscape {
struct Session {
    Session(const Paths& paths,const Session* reuse,std::shared_ptr<Assets> documents)
        : data(std::move(documents)), assets(reuse?reuse->assets:std::make_shared<Assets>(paths)),
          sound(*assets,reuse?&reuse->sound:nullptr), ctx(sound),
          graphics(reuse?reuse->graphics:nullptr) {}
    // Gameplay documents have a shorter lifetime than decoded media.
    std::shared_ptr<Assets> data, assets;
    Json preload;
    using Bindings = std::set<std::array<std::string,4>>;
    Bindings prepared;
    size_t preparedFiles{}, preloadedClips{};
    Sound sound;
    audio::AcousticScene acoustics;
    Context ctx;
    std::unique_ptr<CellStream> cells;
    Physics physics;
    // World copies share the current session's CPU rig and pose cache
    // without extending the lifetime of the player or its mounted assets.
    std::shared_ptr<animation::Sockets> socketCache = std::make_shared<animation::Sockets>();
    animation::Sockets& sockets = *socketCache;
    std::shared_ptr<Graphics> graphics;
#ifdef IFSCAPE_DEV
    // Retain the last game draw while the editor uses the same renderer.
    Json beforeObserver;
    std::optional<Assets::Names> beforeCells;
#endif
    std::unique_ptr<Game> game;
    std::unique_ptr<Script> script;
    bool scriptStarted = false, smooth3D = false;
    std::string project,scene,nextScene,scriptFault;
    Json nextArrival=Json::object();
    bool reload = false, quit = false, starting = true;
    std::map<std::string,Json> pendingSaves;
    std::deque<std::string> pendingLogs, pendingWarnings;
};

class StepTrace;
struct PendingFrames;
struct OfflineMix;
struct RenderHistory;
class Runtime {
public:
    Runtime(Paths files,GraphicsFactory renderer,bool automated);
    ~Runtime();
    Runtime(const Runtime&) = delete;
    Runtime& operator=(const Runtime&) = delete;
    void start(std::string scene={},std::optional<uint32_t> seed=std::nullopt);
    void reset();
    void stop();
    void tick();
    void present(bool finish = false, FrameSample* sample = nullptr, bool continuous = true, float fraction = -1);
    void realtime(double seconds);
    bool active() const { return live_ && !live_->quit; }
    bool acceptsGamepads() const { return active() && !paused_; }
    void prepareAudio() {
        // Native preparation precedes session loading. Browsers can wait
        // until the initial scene has actually decoded a clip.
        if (live_ && !live_->sound.clipCount()) return;
        if (!audioActive_ && !preparedAudio_) preparedAudio_=Sound::prepareOutput();
    }
    void activateAudio(bool silentMonitor=false);
    void saveRecovery(std::function<fs::path()> retry) { saves_.rescue=std::move(retry); }
    void setViewport(int width,int height);
    std::function<Bytes()> deferPng() const {
        if (!live_ || !live_->graphics)
            return {};
        return live_->graphics->deferPng();
    }
    void playerNotice(std::string text) { playerNotice_=std::move(text); }
    Vec2 pointer(Vec2 p) const;
    Context& context();
    const Context& context() const;
#ifndef IFSCAPE_RELEASE
    using UnchangedRow = std::function<bool(const World&, const Entity&, const Vec3&, const Mat4*)>;
    Json inspect(const UnchangedRow& unchanged = {}) const;
    void renderStats(Json& frame) const;
    void beginRecording();
#ifdef IFSCAPE_DEV
    Json observe(const Json& request, const Json* pixels = nullptr);
    void develop(std::unique_ptr<PlaytestIO> io);
    void endDevelop() { playtest_.reset(); }
    Playtest* playtest() const { return playtest_.get(); }
    bool paused() const { return paused_; }
#ifndef __EMSCRIPTEN__
    void primeInput(const Input& initial);
    void reveal() {
        silentMonitor_ = false;
        live_->sound.leaveMonitor();
        clock_.reset();
    }
#endif
#endif
    Json recording() const;
    enum class ReplayMedia { fresh, mounted };
    Json replay(const Json& script,const fs::path& output,ReplayMedia media=ReplayMedia::fresh);
    enum class Inspection { full, progress };
    Json control(const Json& step, const fs::path& output = {}, Inspection inspection = Inspection::full);
    Json released() const;
#endif
private:
    Paths paths_;
    GraphicsFactory renderer_;
#ifndef IFSCAPE_RELEASE
    std::unique_ptr<Recording> recording_;
#endif
    std::unique_ptr<Session> live_;
    Saves saves_;
    FixedClock clock_;
    bool paused_ = false, overlay_ = false, audioActive_ = false;
    bool showError_ = false;
    bool silentMonitor_ = false;
    Sound::Output preparedAudio_;
    std::deque<std::string> logs_, warnings_, errors_;
    int width_{}, height_{};
    std::string playerNotice_;
    double updateMs_{}, renderMs_{}, fps_{}, sampleSeconds_{};
    uint64_t sampleFrames_{}, draws_{};
    uint32_t generation_{};
#ifndef IFSCAPE_RELEASE
    struct Timeline {
        uint64_t ticks{};
        std::vector<uint64_t> sessions;
        std::vector<std::string> scenes;
    };
    std::optional<Timeline> replayTimeline_;
    void endTimeline(Json& report);
    std::optional<Sound::Trace> audioTrace_;
    void beginCues(const Json& request);
    void endCues(Json& report);
#endif
    void replace(std::string scene, std::optional<uint32_t> seed, const Session* reuse, Json* reload = nullptr,
                 Json arrival = Json::object(), std::optional<Assets::Trial>* deferredMedia = nullptr);
    void finish(Session& session);
    void message(std::deque<std::string>& collection,std::string text);
    void diagnostic(Session& session,bool warning,std::string text);
    void submit(bool diagnostics=true);
    void retainPrevious();
    void drawGameOnly(bool continuous = false, bool finish = true, float fraction = -1);
    void gameplay(const char* hook);
    void animate();
    void trimMedia();
#ifdef IFSCAPE_DEV
    void trimPreview(const World* view = nullptr);
#endif
#ifndef IFSCAPE_RELEASE
    Json benchmark(int frames, int warmup, bool render, Json* trace);
    friend class PacedReplay;
    friend class StepTrace;
    std::unique_ptr<StepTrace> beginReplay(const Json& script,Json& report,ReplayMedia media);
    void endReplay(Json& report);
    void apply(const Json& step, Json& report, const fs::path& output, StepTrace* trace,
               PendingFrames* frames = nullptr, OfflineMix* mix = nullptr, RenderHistory* history = nullptr);
#endif
    friend class Context;
#ifdef IFSCAPE_DEV
    friend class Playtest;
    std::unique_ptr<Playtest> playtest_;
    std::function<void()> sessionObserver_;
    void adoptReplay(Runtime& candidate);
#endif
};
} // namespace ifscape
