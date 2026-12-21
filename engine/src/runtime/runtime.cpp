#include "runtime.hpp"
#include "audio/soundbank.hpp"
#include "physics/cloth/surface.hpp"
#include "scene/components.hpp"
#include <ifscape/collision3d.hpp>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <stdexcept>
#ifdef _WIN32
#include <windows.h>
#include <psapi.h>
#elif defined(__EMSCRIPTEN__)
#include <emscripten/heap.h>
#endif

namespace ifscape {
namespace {
using Clock = std::chrono::steady_clock;
double elapsed(Clock::time_point start) {
    return std::chrono::duration<double,std::milli>(Clock::now()-start).count();
}
#ifndef IFSCAPE_RELEASE
void checkRegionIds(const Context& c) {
    // A game can create an entity after registering its screen labels.
    for (const auto& [id,_] : c.regions()) if (c.world.entities().contains(id))
        throw std::invalid_argument("region id collides with a scene entity: "+id);
}
#endif
// Match every lookup in Renderer::prepare and Stage::prepare. The manifest
// preload list is compared separately, before any cache is shared.
Session::Bindings bindings(const Context& c) {
    Session::Bindings result;
    if (!c.world.environment.ibl.empty()) result.insert({"probe",c.world.environment.ibl,{},{}});
    if (!c.world.environment.irradiance.empty())
        result.insert({"irradiance", c.world.environment.irradiance, {}, {}});
    if (!c.world.environment.look.empty())
        result.insert({"look", c.world.environment.look, {}, {}});
    for (const auto& [id,e]:c.world.entities()) {
        if (e.probe) result.insert({"probe",e.probe->map,{},{}});
        for (const auto& [_, field] : e.particles3d)
            if (!field.texture.empty())
                result.insert({"image", field.texture, {}, {}});
        if (e.decal)
            for (const auto* path : e.decal->textures())
                if (!path->empty())
                    result.insert({"map", *path, {}, {}});
        if (e.sprite) result.insert({"image",e.sprite->texture,{},{}});
        if (e.mesh) {
            const auto& m=*e.mesh;
            for (const auto& [slot,material]:m.materials)
                for (const auto* file : material.textures())
                    if (!file->empty()) result.insert({"map",*file,{},{}});
            for (const auto* model:{&m.model,&m.lodModel}) if (!model->empty()) {
                    if (!m.instances.empty())
                        result.insert({"placements", *model, m.instances, {}});
                    result.insert({"mesh", *model, m.texture, m.animation});
                    if (!m.blendAnimation.empty())
                        result.insert({"mesh", *model, m.texture, m.blendAnimation});
                    for (const auto& layer : m.layers) {
                        result.insert({"mesh", *model, m.texture, layer.animation});
                        if (!layer.reference.empty())
                            result.insert({"mesh", *model, m.texture, layer.reference});
                        result.insert({"branch", *model, layer.root, {}});
                        for (const auto& node : layer.exclude)
                            result.insert({"branch", *model, layer.root, node});
                    }
                for (const auto& constraint:m.constraints)
                    result.insert({"constraint",*model,constraint.node,constraint.type});
                for (const auto& morph:m.morphs)
                    result.insert({"morph",*model,morph.node,morph.target});
                if (!m.nodes.empty())
                    for (const auto& [key, visible] : m.nodes.values())
                        result.insert({"node", *model, key, {}});
            }
        }
    }
    for (const auto& p:c.particles) {
        if (p.model.empty()) result.insert({"image",p.texture,{},{}});
        else result.insert({"mesh",p.model,{},{}});
    }
    for (const auto& cmd:c.ui.commands()) {
        if (cmd.kind==UI::Command::Image) result.insert({"image",cmd.content,{},{}});
        if (cmd.kind==UI::Command::Lighting) result.insert({"light2D",{},{},{}});
    }
    return result;
}
#ifndef IFSCAPE_RELEASE
void memory(Json& perf) {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS counters{};
    if (GetProcessMemoryInfo(GetCurrentProcess(),&counters,sizeof(counters))) {
        perf["memoryKind"] = "workingSet";
        perf["memoryBytes"] = counters.WorkingSetSize;
        perf["peakBytes"] = counters.PeakWorkingSetSize;
    }
#elif defined(__EMSCRIPTEN__)
    perf["memoryKind"]="wasmHeap";
    perf["memoryBytes"]=emscripten_get_heap_size();
#endif
}
#endif
} // namespace

Viewport Viewport::fit(int w,int h,int lw,int lh) {
    const float ratio=std::min(float(w)/lw,float(h)/lh);
    const int cw=std::max(1,int(std::lround(ratio*lw))), ch=std::max(1,int(std::lround(ratio*lh)));
    return {(w-cw)/2,(h-ch)/2,cw,ch};
}
Vec2 Viewport::map(Vec2 p,int lw,int lh) const {
    return (p-Vec2(x,y))*Vec2(float(lw)/width,float(lh)/height);
}
Runtime::Runtime(Paths files,GraphicsFactory renderer,bool automated)
    : paths_(std::move(files)), renderer_(std::move(renderer)), saves_(automated) {}
Runtime::~Runtime() { stop(); }
Context& Runtime::context() {
    if (!live_) throw std::logic_error("no active session");
    return live_->ctx;
}
const Context& Runtime::context() const {
    if (!live_) throw std::logic_error("no active session");
    return live_->ctx;
}
void Runtime::message(std::deque<std::string>& collection,std::string text) {
    if (collection.size()>=64) collection.pop_front();
    std::fprintf(stderr,"[ifscape] %s\n",text.c_str());
    collection.push_back(std::move(text));
}
void Runtime::diagnostic(Session& session,bool warning,std::string text) {
    if (!session.starting) return message(warning?warnings_:logs_,std::move(text));
    auto& pending=warning?session.pendingWarnings:session.pendingLogs;
    if (pending.size()>=64) pending.pop_front();
    pending.push_back(std::move(text));
}
void Runtime::start(std::string scene,std::optional<uint32_t> seed) {
    replace(std::move(scene),seed,nullptr);
}
static void checkArrival(const Json& value) {
    if (!value.is_object()) throw std::invalid_argument("arrival must be a JSON object");
    int remaining=16384;
    const auto visit=[&](auto&& self,const Json& item,int depth)->void {
        if (depth>32 || --remaining<0) throw std::invalid_argument("arrival exceeds 32 levels or 16384 values");
        if (item.is_discarded() || item.is_binary() || (item.is_number_float() && !std::isfinite(item.get<double>())))
            throw std::invalid_argument("arrival must contain finite JSON values");
        if (item.is_structured()) for (const auto& child:item) self(self,child,depth+1);
    };
    visit(visit,value,0);
}
void Runtime::replace(std::string scene, std::optional<uint32_t> seed, const Session* reuse, Json* reload, Json arrival,
                      std::optional<Assets::Trial>* deferredMedia) {
    checkArrival(arrival);
    // Build the next session while the old one is still usable. Failed shader,
    // file, scene and game-start operations roll back as a single replacement.
    auto data=reuse && !reload ? reuse->data : std::make_shared<Assets>(paths_);
    const auto cfg=data->json("game.json");
    if (cfg.contains("pixelArt") && !cfg.at("pixelArt").is_boolean())
        throw std::invalid_argument("game.json: expected a boolean at /pixelArt");
    const bool pixelArt=cfg.value("pixelArt",false);
    auto preload=cfg.value("preload",Json::array());
    if (!preload.is_array()) throw std::invalid_argument("preload must be an array");
    audio::expandSoundBanks(*data,preload);
    // Studio can validate a first draw in an isolated Runtime before
    // accepting a replacement. Preserve the old media until that commits.
    std::optional<Assets::Trial> immediateMedia;
    auto& trial = deferredMedia ? *deferredMedia : immediateMedia;
    if (reload) {
        // A prefetch lane belongs to the mounted version of a streaming
        // level. Unconsumed, speculative files have no active version hash.
        if (reuse && reuse->cells) {
            (*reload)["streaming"] = true;
            reuse = nullptr;
        }
        if (reuse && reuse->ctx.pixelArt!=pixelArt) {
            (*reload)["pixelArtChanged"]=true;
            reuse=nullptr;
        }
        if (reuse && preload!=reuse->preload) {
            (*reload)["preloadChanged"]=true;
            reuse=nullptr;
        }
        if (reuse && !reuse->assets->unchanged(*reload)) reuse=nullptr;
        // A session may have lazily loaded files after prepare, or played a
        // clip outside the preload list. Those lifetimes end on a fresh load.
        if (reuse && (reuse->assets->count()!=reuse->preparedFiles ||
                      reuse->sound.clipCount()!=reuse->preloadedClips)) {
            (*reload)["dynamicMedia"]=true;
            reuse=nullptr;
        }
        if (reuse) trial.emplace(*reuse->assets);
        (*reload)["mode"]=reuse?"data":"full";
        (*reload)["reusedGraphics"]=false;
        (*reload)["reusedClips"]=reuse?reuse->sound.clipCount():0;
    }
    auto candidate = std::make_unique<Session>(paths_,reuse,std::move(data));
    auto& s = *candidate;
    auto& c = s.ctx;
    s.preload=std::move(preload);
    s.smooth3D=cfg.value("player",Json::object()).value("smooth3D",false);
    c.width=cfg.at("width"); c.height=cfg.at("height");
    c.pixelArt=pixelArt;
    if (c.width<1 || c.height<1 || c.width>16384 || c.height>16384)
        throw std::invalid_argument("invalid design resolution");
    c.config=cfg.value("config",Json::object());
    c.arrival_=std::move(arrival);
    if (!c.config.is_object()) throw std::invalid_argument("config must be an object");
    c.reseed(seed.value_or(cfg.value("seed",1u)));
    c.runtime_=this;
    c.session_=&s;
    s.project=cfg.at("id").get<std::string>();
    if (live_ && live_->project!=s.project)
        throw std::invalid_argument("game id changed, rebuild and restart the player");
    s.scene=scene.empty() ? cfg.at("scene").get<std::string>() : std::move(scene);
    try {
        const auto description = s.data->json(s.scene);
        c.world = World::fromJson(description, [&](const std::string& name) { return s.data->json(name); });
        c.world.media_ = s.assets;
        c.world.sockets_ = s.socketCache;
        // Validate authored attachments before a game hook can observe or
        // mutate them. The initial decode only had the structural document.
        for (const auto& [id, entity] : c.world.entities())
            if (!entity.parentNode.empty())
                c.world.matrix(id);
        if (description.contains("partition")) {
            s.cells = std::make_unique<CellStream>(description.at("partition"), paths_, c.world);
            s.cells->update(c);
        }
        if (!description.contains("camera2d") || !description.at("camera2d").contains("center"))
            c.world.camera2d.center=Vec2(c.width,c.height)*.5f;
    } catch (const std::exception& e) { throw std::runtime_error(s.scene+": "+e.what()); }
    for (const auto& entry : s.preload) {
        const auto name = entry.get<std::string>();
        const auto ext=assetExtension(name);
        if (ext==".wav" || ext==".ogg") {
            // Shared media may not otherwise look up their backing files.
            if (trial) s.assets->bytes(name);
            s.sound.preload(name);
        }
        else if (ext==".json" || ext==".lua") s.data->bytes(name);
        else s.assets->bytes(name);
    }
    s.preloadedClips=reuse?reuse->preloadedClips:s.sound.clipCount();
    s.game=createGame();
    if (!s.game) throw std::runtime_error("createGame returned nullptr");
    if (cfg.contains("script")) {
        if (!cfg.at("script").is_string())
            throw std::invalid_argument("game.json: expected a string at /script");
        s.script=std::make_unique<Script>(*s.data,cfg.at("script").get<std::string>());
    }
    saves_.configure(paths_.saves,s.project);
#ifndef IFSCAPE_RELEASE
    // Only publish startup sounds once the new session has committed.
    std::optional<Sound::Trace> pendingCues;
    if (audioTrace_) s.sound.trace=&pendingCues.emplace();
#endif
    bool started=false;
    try {
        s.game->start(c);
        started=true;
        if (s.script) {
            s.script->call("start",c);
            s.scriptStarted=true;
        }
        if (s.cells)
            s.cells->update(c);
        c.world.validate();
        if (!renderer_)
            for (const auto& [id, entity] : c.world.entities())
                if (entity.mesh && !entity.mesh->nodes.empty())
                    s.sockets.validateNodes(*s.assets, *entity.mesh, entity.mesh->nodes);
#ifndef IFSCAPE_RELEASE
        checkRegionIds(c);
#endif
        s.physics.sync(c.world);
        cloth::update(c, *s.assets, 0);
        s.acoustics.step(c,s.sound,true);
        if (renderer_) {
            if (!s.graphics) s.graphics=renderer_(*s.assets);
            // Resolve UI assets too, before accepting a replacement session.
            s.game->draw(c);
            if (s.script) s.script->call("draw",c);
            s.prepared=bindings(c);
            if (reload && reuse) {
                // A changed binding could allocate a texture or model before
                // another lookup fails. Keep those writes off the old renderer.
                if (s.prepared!=reuse->prepared) s.graphics=renderer_(*s.assets);
                else (*reload)["reusedGraphics"]=true;
            }
            s.graphics->prepare(c,s.preload);
            c.ui.clear();
        }
#ifdef __EMSCRIPTEN__
        // Allocation and decoding can still fail after gameplay start.
        // Keep the old scene playing until all startup sources are ready.
        if (audioActive_ && live_) s.sound.stageHandoff(live_->sound,true);
#endif
    } catch (...) {
        // Discard staged saves and diagnostics, including those from stop().
        if (started) finish(s);
        if (reload && (!s.pendingWarnings.empty() || !s.pendingLogs.empty()))
            (*reload)["diagnostics"]={{"warnings",s.pendingWarnings},{"logs",s.pendingLogs}};
        throw;
    }
    const bool sharedRenderer=reuse && s.graphics && s.graphics==reuse->graphics;
    if (immediateMedia)
        immediateMedia->commit(!sharedRenderer);
    s.preparedFiles=reuse && (!reload || sharedRenderer)?reuse->preparedFiles:s.assets->count();
    if (!live_) {
        paused_=false; overlay_=false;
        clock_.reset();
#ifndef IFSCAPE_RELEASE
        recording_.reset();
#endif
    }
    else s.sound.transferDevice(live_->sound);
    stop();
    live_=std::move(candidate);
#ifndef IFSCAPE_RELEASE
    if (pendingCues) {
        s.sound.trace=&*audioTrace_;
        audioTrace_->push({{"kind","reset"}});
        for (auto& cue:pendingCues->events) audioTrace_->push(std::move(cue));
        audioTrace_->overflow|=pendingCues->overflow;
    }
#endif
    s.starting=false;
    for (auto& entry:s.pendingLogs) message(logs_,std::move(entry));
    for (auto& entry:s.pendingWarnings) message(warnings_,std::move(entry));
    s.pendingLogs.clear(); s.pendingWarnings.clear();
#ifndef IFSCAPE_RELEASE
    c.input.recording_=recording_.get();
#endif
    for (const auto& [key,value]:s.pendingSaves) c.save(key,value);
    s.pendingSaves.clear();
    if (audioActive_ && !s.sound.activate(silentMonitor_)) message(warnings_,"failed to reactivate audio");
    if (!width_ || !height_) setViewport(c.width,c.height);
    showError_=false;
    updateMs_=renderMs_=fps_=sampleSeconds_=0;
    draws_=sampleFrames_=0; ++generation_;
#ifndef IFSCAPE_RELEASE
    if (replayTimeline_) {
        replayTimeline_->sessions.push_back(replayTimeline_->ticks);
        replayTimeline_->scenes.push_back(s.scene);
    }
#endif
#ifdef IFSCAPE_DEV
    if (playtest_) playtest_->sessionChanged();
    if (sessionObserver_) sessionObserver_();
#endif
}
void Runtime::finish(Session& session) {
    try { session.game->stop(session.ctx); }
    catch (const std::exception& e) { session.ctx.warn(std::string("stop: ")+e.what()); }
    catch (...) { session.ctx.warn("stop: unknown exception"); }
    if (session.scriptStarted) {
        try { session.script->call("stop",session.ctx); }
        catch (const std::exception& e) { session.ctx.warn(std::string("script stop: ")+e.what()); }
    }
}
void Runtime::stop() {
    if (!live_) return;
    finish(*live_);
    live_.reset();
}
void Runtime::reset() {
    if (!live_) throw std::logic_error("cannot reset a stopped session");
    replace(live_->scene,context().seed,live_.get(),nullptr,context().arrival());
}
#ifndef IFSCAPE_RELEASE
void Runtime::beginRecording() {
    if (!active() || context().frame || recording_)
        throw std::invalid_argument("start recording on a fresh player at frame zero");
    recording_=std::make_unique<Recording>(live_->scene,context().seed,context().arrival());
    context().input.recording_=recording_.get();
}
Json Runtime::recording() const {
    if (!recording_) throw std::logic_error("recording not enabled");
    return recording_->exportScript();
}
#endif
#ifdef IFSCAPE_DEV
void Runtime::develop(std::unique_ptr<PlaytestIO> io) {
    if (!recording_) beginRecording();
    playtest_=std::make_unique<Playtest>(*this,std::move(io));
}
void Runtime::adoptReplay(Runtime& candidate) {
    // Only the fully checked player is promoted. The candidate retained its
    // own assets, physics objects, recording and in-memory saves throughout.
    auto& next=*candidate.live_;
#ifdef __EMSCRIPTEN__
    if (audioActive_) next.sound.stageHandoff(live_->sound,false);
#endif
    next.sound.transferDevice(live_->sound);
    stop();
    live_=std::move(candidate.live_);
    next.ctx.runtime_=this;
    recording_=std::move(candidate.recording_);
    saves_=std::move(candidate.saves_);
    generation_=candidate.generation_;
    logs_=std::move(candidate.logs_);
    errors_=std::move(candidate.errors_);
    warnings_=std::move(candidate.warnings_);
    overlay_=candidate.overlay_;
    showError_=false;
    paused_=true;
    clock_.reset();
    updateMs_ = candidate.updateMs_;
    renderMs_ = candidate.renderMs_;
    fps_ = sampleSeconds_ = 0;
    draws_ = sampleFrames_ = 0;
    if (audioActive_ && !next.sound.activate(silentMonitor_)) message(warnings_,"failed to reactivate audio");
}
#endif
void Runtime::activateAudio(bool silentMonitor) {
    if (!live_ || audioActive_) return;
    silentMonitor_=silentMonitor;
#ifdef __EMSCRIPTEN__
    try { audioActive_=live_->sound.activate(silentMonitor,std::move(preparedAudio_)); }
    catch (const std::exception& e) {
        message(warnings_,std::string("audio device unavailable: ")+e.what());
        return;
    }
#else
    audioActive_=live_->sound.activate(silentMonitor,std::move(preparedAudio_));
#endif
    if (!audioActive_) message(warnings_,"audio device unavailable");
}
void Runtime::setViewport(int w,int h) { width_=std::max(1,w); height_=std::max(1,h); }
Vec2 Runtime::pointer(Vec2 point) const {
    const auto& c=context();
    return Viewport::fit(width_,height_,c.width,c.height).map(point,c.width,c.height);
}
void Runtime::animate() {
    auto& c=context();
    c.worldTime+=FixedClock::period;
    for (const auto& [id,object] : c.world.entities()) {
        if ((!object.sprite || object.sprite->fps<=0) && !object.mesh) continue;
        auto& e=c.world.get(id);
        if (e.sprite && e.sprite->fps>0 && e.sprite->frames>1) {
            auto& s=*e.sprite;
            s.time+=dt;
            const float duration=s.frames/s.fps;
            s.time=s.loop ? std::fmod(s.time,duration) : std::min(s.time,duration);
            s.frame=std::min(s.frames-1,int(s.time*s.fps));
        }
        if (e.mesh) e.mesh->advance(dt);
    }
    for (auto& p : c.particles) p.advance(dt);
    std::erase_if(c.particles,[](const Particle& p){ return p.age>=p.life; });
    for (auto& [id,strip]:c.trails) {
        for (auto& sample:strip) sample.age+=dt;
        std::erase_if(strip,[](const TrailSample& s){return s.age>=s.life;});
    }
    std::erase_if(c.trails,[](const auto& item){return item.second.empty();});
}
void Runtime::gameplay(const char* hook) {
    if (!live_->script) return;
    try { live_->script->call(hook,live_->ctx); }
    catch (const std::exception& e) {
        // This session was already committed. A later callback may have made
        // partial changes. Keep diagnostics and controls alive until a reload.
        live_->scriptFault=e.what();
        message(errors_,live_->scriptFault);
        showError_=paused_=true;
        live_->ctx.input.clear();
        throw;
    }
}
void Runtime::tick() {
    if (!active()) return;
    if (!live_->scriptFault.empty()) throw std::runtime_error(live_->scriptFault);
#ifdef IFSCAPE_DEV
    if (live_->beforeCells)
        trimPreview();
    if (playtest_ && playtest_->opened()) playtest_->beforeTick();
#endif
#ifndef IFSCAPE_RELEASE
    if (recording_) recording_->tick();
    if (replayTimeline_) ++replayTimeline_->ticks;
    if (audioTrace_) ++audioTrace_->tick;
#endif
    const auto startTime=Clock::now();
    auto& c=context();
    c.events.clear();
    c.playedThisStep_.clear();
#ifndef IFSCAPE_RELEASE
    c.regions_.clear();
#endif
    ++c.frame; c.time=double(c.frame)*FixedClock::period;
#ifndef IFSCAPE_RELEASE
    if (c.input.pressed("F3")) {
        if (showError_) showError_=false;
        else overlay_=!overlay_;
    }
    if (c.input.pressed("F5")) live_->reload=true;
#endif
    live_->game->update(c,dt);
    gameplay("update");
    if (live_->cells && live_->cells->update(c) && c.frozen)
        live_->physics.sync(c.world);
    if (!c.frozen) {
        live_->physics.step(c.world,c.contacts);
        animate();
    }
    live_->game->afterPhysics(c,dt);
    gameplay("afterPhysics");
    cloth::update(c, *live_->assets, c.frozen ? 0 : dt);
#ifdef _WIN32
    live_->sound.collectHeadphones();
#endif
    live_->acoustics.step(c,live_->sound);
    if (live_->cells && live_->cells->requestedTrim())
        trimMedia();
    if (live_->cells && live_->graphics)
        live_->cells->prefetch(*live_->graphics);
#ifndef IFSCAPE_RELEASE
    checkRegionIds(c);
#endif
    c.input.endFrame();
    updateMs_=elapsed(startTime);
    if (!active() || (live_->nextScene.empty() && !live_->reload)) return;
    const std::string name=live_->nextScene.empty() ? live_->scene : live_->nextScene;
    Json arrival=live_->nextScene.empty()?c.arrival():std::move(live_->nextArrival);
    const bool cached=!live_->reload && name==live_->scene;
    live_->nextScene.clear(); live_->nextArrival=Json::object(); live_->reload=false;
#if !defined(IFSCAPE_RELEASE) || defined(__EMSCRIPTEN__)
    try { replace(name,c.seed,cached?live_.get():nullptr,nullptr,std::move(arrival)); }
#ifndef IFSCAPE_RELEASE
    catch (const std::exception& e) {
#else
    catch (const Sound::HandoffFailure& e) {
#endif
        message(errors_,std::string("retained previous scene after reload failure: ")+e.what());
        showError_=true;
    }
#else
    replace(name,c.seed,cached?live_.get():nullptr,nullptr,std::move(arrival));
#endif
}
void Runtime::submit(bool diagnostics) {
    auto& c=context();
    c.ui.clear();
    if (live_->scriptFault.empty()) {
        live_->game->draw(c);
        gameplay("draw");
    }
#ifndef IFSCAPE_RELEASE
    if (diagnostics && (overlay_ || showError_)) {
        char line[192];
        std::snprintf(line,sizeof(line),"Ifscape %s    %.1f fps    %zu entities    %d draws    %.2f + %.2f ms",
                      version,fps_,c.world.entities().size(),live_->graphics->drawCalls(),updateMs_,renderMs_);
        c.ui.rect({8,8,760,38},{.015f,.025f,.06f,.87f},8);
        c.ui.text(line,{22,15},19);
        if (showError_ && !errors_.empty()) {
            c.ui.rect({8,49,float(c.width-16),34},{.55f,.08f,.04f,.95f},6);
            c.ui.text(errors_.back().substr(0,140),{20,56},16);
        }
    }
#endif
}
// Repaint the current game tick, including its own screen-space HUD.
// Feedback, replay and a native Studio pause must agree on this image.
void Runtime::drawGameOnly(bool continuous, bool finish, float fraction) {
    if (!live_ || !live_->graphics)
        throw std::runtime_error("capture needs a renderer");
    submit(false);
    live_->graphics->draw(context(), width_, height_, finish, nullptr, continuous, fraction);
#ifdef IFSCAPE_DEV
    live_->beforeObserver = nullptr;
#endif
}
void Runtime::present(bool finish, FrameSample* sample, bool continuous, float fraction) {
    if (!live_ || !live_->graphics) throw std::runtime_error("rendering requires an active window or WebGL canvas");
    const auto startTime=Clock::now();
    submit();
#ifdef IFSCAPE_DEV
    if (playtest_) playtest_->draw();
#endif
    if (!playerNotice_.empty()) {
        auto& c=context();
        const float font=std::min(21.f,float(c.width)/std::max(40.f,float(playerNotice_.size())*.72f));
        const float width=font*std::max(15.f,float(playerNotice_.size())*.66f);
        c.ui.rect({(c.width-width)*.5f,font*1.4f,width,font*2.3f},hex("#0b1727",.93f),font*.55f);
        c.ui.text(playerNotice_,{c.width*.5f,font*1.9f},font,hex("#c1ffef"),Align::Center);
    }
    live_->graphics->draw(context(), width_, height_, finish, sample, continuous, fraction);
#ifdef IFSCAPE_DEV
    live_->beforeObserver = nullptr;
#endif
    renderMs_=elapsed(startTime);
    ++draws_;
}
void Runtime::retainPrevious() {
    if (active() && live_->smooth3D && live_->graphics)
        live_->graphics->retainPrevious(context());
}
void Runtime::realtime(double seconds) {
    if (!active()) return;
    double dtReal=seconds;
#ifdef IFSCAPE_DEV
    if (playtest_) dtReal=playtest_->service(seconds);
#endif
    if (!active()) return;
#ifndef IFSCAPE_RELEASE
    if (!live_->scriptFault.empty() && context().input.pressed("F5")) {
        context().input.clear();
        const auto report=control({{"op","reload"}});
        if (report.at("ok").get<bool>()) paused_=false;
        else message(errors_,report.at("errors").front().get<std::string>());
    }
    try {
        if (!paused_ && live_->scriptFault.empty())
            clock_.advance(dtReal,[this]{ tick(); },[this]{ retainPrevious(); });
        if (!active()) return;
        const bool smooth = live_->smooth3D && !paused_ && live_->scriptFault.empty();
        present(false, nullptr, true, smooth ? float(clock_.fraction()) : -1.f);
    } catch (const std::exception&) {
        if (!live_ || live_->scriptFault.empty()) throw;
        clock_.reset();
        present();
    }
    sampleSeconds_+=seconds; ++sampleFrames_;
    if (sampleSeconds_>=.5) {
        fps_=sampleFrames_/sampleSeconds_;
        sampleFrames_=0; sampleSeconds_=0;
    }
#else
    clock_.advance(dtReal,[this]{ tick(); },[this]{ retainPrevious(); });
    if (active()) present(false, nullptr, true, live_->smooth3D ? float(clock_.fraction()) : -1.f);
#endif
}
#ifndef IFSCAPE_RELEASE
void Runtime::renderStats(Json& frame) const {
    // Studio presents after control or replay. A private observer may have
    // drawn a different camera or a thumbnail since the previous game draw.
    if (!live_ || frame.at("frame") != context().frame || frame.at("generation") != generation_ ||
        frame.at("scene") != live_->scene)
        return;
    auto& perf = frame["performance"];
    perf["renderMs"] = renderMs_;
    perf["renderedFrames"] = draws_;
#ifdef IFSCAPE_DEV
    if (!live_->beforeObserver.is_null()) {
        perf["drawCalls"] = live_->beforeObserver.at("calls");
        frame["resources"]["gpu"] = live_->beforeObserver.at("gpu");
        return;
    }
#endif
    perf["drawCalls"] = live_->graphics ? live_->graphics->drawCalls() : 0;
    if (live_->graphics)
        frame["resources"]["gpu"] = live_->graphics->stats();
}
Json Runtime::inspect(const UnchangedRow& unchanged) const {
    const auto& c=context();
    Json j = scene::worldHeader(c.world);
    auto& rows = (j["entities"] = Json::object()).get_ref<Json::object_t&>();
    for (const auto& [id, entity] : c.world.entities()) {
        if (entity.mesh && entity.mesh->cloth)
            j["cloth3d"][id] = c.cloth3D(id);
        const Vec3 position(c.world.spatial(entity, false)[3]);
        std::optional<Mat4> node;
        if (!entity.parentNode.empty())
            node = c.world.nodeFrame(entity, c.world.get(entity.parent));
        // Streaming decorates rows with source metadata later in this pass.
        // Only an ordinary scene's row is complete at this point.
        if (unchanged && !live_->cells && unchanged(c.world, entity, position, node ? &*node : nullptr))
            continue;
        rows.emplace_hint(rows.end(), id, scene::entityRow(c.world, entity, &position, node ? &*node : nullptr));
    }
    j.erase("prefabs");
    for (const auto& [id,region] : c.regions()) {
        const auto& r=region.bounds;
        j["regions"][id]={{"bounds",{r.x,r.y,r.w,r.h}},{"layer",region.layer},{"order",region.order}};
    }
    j["version"]=version; j["scene"]=live_->scene;
    if (!c.arrival().empty()) j["arrival"]=c.arrival();
    j["frame"]=c.frame; j["time"]=c.time; j["paused"]=paused_; j["frozen"]=c.frozen;
    j["worldTime"]=c.worldTime;
    if (!c.trails.empty()) {
        auto& trails=j["trails"];
        for (const auto& [name,samples]:c.trails) if (!samples.empty()) {
            const Vec3 tip=samples.back().point;
            trails[name]={{"samples",samples.size()},{"tip",{tip.x,tip.y,tip.z}},{"width",samples.back().width}};
            if (const auto& base=samples.back().base) trails[name]["base"]={base->x,base->y,base->z};
        }
    }
    j["seed"]=c.seed; j["config"]=c.config; j["state"]=c.state; j["particles"]=c.particles.size();
    j["generation"]=generation_; j["running"]=active();
    auto& contacts=j["contacts"]=Json::array();
    for (const auto& pair : c.contacts)
        contacts.push_back(pair.toJson());
    if (!c.world.joints3D().empty())
        j["joints3d"] = Json::object();
    for (const auto& [id, joint] : c.world.joints3D())
        j["joints3d"][id] = joint.toJson(true);
    auto& events=j["events"]=Json::array();
    for (const auto& e : c.events) events.push_back({{"type",e.type},{"data",e.data}});
    j["resources"]=live_->assets->stats(live_->data.get()); j["audio"]=live_->sound.stats(); j["input"]=c.input.toJson();
    live_->physics.describeMeshes(c.world, j["resources"]);
    if (live_->cells)
        live_->cells->inspect(j);
    if (live_->acoustics.used()) j["audio"]["acoustics"]=c.acousticInfo();
    auto& perf=j["performance"];
    perf = {{"fps", fps_},
            {"updateMs", updateMs_},
            {"droppedSteps", clock_.dropped()},
            {"bodies", live_->physics.count()},
            {"viewport", {width_, height_}}};
    renderStats(j);
    if (live_->script) {
        j["script"]=live_->script->inspect();
        if (!live_->scriptFault.empty()) j["script"]["fault"]=live_->scriptFault;
        j["resources"]["lua"]={{"count",Script::liveCount()},{"bytes",Script::liveBytes()}};
    }
    memory(perf);
#ifdef IFSCAPE_DEV
    if (playtest_) j["playtest"]=playtest_->inspect();
#endif
    j["warnings"]=warnings_; j["errors"]=errors_; j["logs"]=logs_;
    return j;
}
Json Runtime::released() const {
    return {{"liveFiles",Assets::liveFiles()},{"liveBytes",Assets::liveBytes()},
            {"luaVMs",Script::liveCount()},{"luaBytes",Script::liveBytes()},
            {"decodedBytes",Sound::liveDecodedBytes()},{"sessionActive",bool(live_)}};
}
#endif
std::optional<Hit> Context::raycast(Vec3 o,Vec3 d,float range,const std::string& ignore,uint16_t mask) const {
    return session_->physics.raycast(o,d,range,ignore,mask);
}
Json Context::acousticInfo() const {
    return session_ ? session_->acoustics.inspect(*this,session_->sound) : Json::object();
}
Collision3D Context::collision3D() const { return Collision3D(session_->physics); }
void Context::stream3D(std::vector<Vec3> sources, const std::vector<std::string>& pinned) {
    if (!session_ || !session_->cells)
        throw std::logic_error("stream3D needs a scene partition");
    if (session_->cells->overrideSources(*this, std::move(sources), pinned) && !session_->starting)
        session_->physics.sync(world);
}
Json Context::cells3D() const {
    return session_ && session_->cells ? session_->cells->state() : Json(nullptr);
}
void Context::scene(std::string path,Json data) {
    checkArrival(data);
    session_->nextScene=std::move(path);
    session_->nextArrival=std::move(data);
}
void Context::reset() { scene(session_->scene,arrival()); }
void Context::reload() { session_->reload=true; }
bool Context::scripted() const { return session_ && bool(session_->script); }
void Context::quit() { session_->quit=true; }
Mat4 Context::socket(const std::string& id,std::string_view node) const {
    if (!session_) throw std::logic_error("socket requires an active session");
    return session_->sockets.sample(*session_->assets,world,id,node);
}
void Context::nodes3D(const std::string& id, NodeRules3D rules) {
    if (!session_)
        throw std::logic_error("nodes3D requires an active session");
    auto& e = world.get(id);
    if (!e.mesh || e.mesh->model.starts_with("@"))
        throw std::invalid_argument(id + ": nodes3D requires a glTF mesh");
    session_->sockets.validateNodes(*session_->assets, *e.mesh, rules);
    if (e.body3d && e.body3d->shape == "mesh" && e.body3d->model.empty() && e.body3d->nodes.empty()) {
        Entity trial = e;
        trial.mesh->nodes = rules;
        world.collisionMesh(trial);
    }
    e.mesh->nodes = std::move(rules);
}
bool Context::nodeVisible3D(const std::string& id, std::string_view node) const {
    if (!session_)
        throw std::logic_error("nodeVisible3D requires an active session");
    const auto& e = world.get(id);
    if (!e.mesh || e.mesh->model.starts_with("@"))
        throw std::invalid_argument(id + ": nodeVisible3D requires a glTF mesh");
    const auto& mesh = *e.mesh;
    const auto& layout = session_->sockets.layout(*session_->assets, mesh.model);
    const auto index = layout.resolve(node, mesh.model);
    std::vector<uint8_t> mask;
    layout.select(mesh.nodes, mask, mesh.model);
    return mask.empty() || mask[index];
}
float Context::morph3D(const std::string& id,std::string_view node,std::string_view target) const {
    if (!session_) throw std::logic_error("morph3D requires an active session");
    const auto& e=world.get(id);
    if (!e.mesh || e.mesh->model.starts_with("@")) throw std::invalid_argument(id+": morph3D requires a glTF mesh");
    return session_->sockets.morph(*session_->assets,*e.mesh,node,target);
}
void Context::log(std::string s) { runtime_->diagnostic(*session_,false,std::move(s)); }
void Context::warn(std::string s) { runtime_->diagnostic(*session_,true,std::move(s)); }
Json Context::load(const std::string& key,Json fallback) const {
    if (auto it=session_->pendingSaves.find(key);it!=session_->pendingSaves.end()) return it->second;
    try { return runtime_->saves_.load(key,fallback); }
    catch (const std::exception& e) { runtime_->diagnostic(*session_,true,e.what()); return fallback; }
}
void Context::save(const std::string& key,const Json& value) {
    if (session_->starting) { session_->pendingSaves[key]=value; return; }
    try { runtime_->saves_.save(key,value); }
    catch (const std::exception& e) { warn(e.what()); }
}
Json Context::readJson(const std::string& path) const { return session_->data->json(path); }
Material3D Context::loadMaterial3D(const std::string& path) const {
    scene::MaterialLibrary library([&](const std::string& name) { return readJson(name); });
    Material3D value;
    library.apply(value, {{"source", path}});
    return value;
}
} // namespace ifscape
