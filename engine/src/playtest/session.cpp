#include "panel.hpp"
#include "pixels.hpp"
#include "core/hash.hpp"
#include "runtime/runtime.hpp"
#include <ifscape/input_track.hpp>
#include <algorithm>
#include <optional>
#include <stdexcept>

namespace ifscape {
namespace {
// A visible player can be letterboxed or minimized. Capture both color
// and surfaces at the game's logical size, then restore the real window.
struct RestoreViewport {
    Runtime& player;
    int width, height;
    ~RestoreViewport() { player.setViewport(width, height); }
};

// Keep live scrubbing input-only. A recording cannot direct disk writes,
// inject an arbitrary world state or run test-control operations.
uint32_t duration(const Json& track) {
    if (!track.is_object() || track.contains("initial") || !track.at("steps").is_array())
        throw std::invalid_argument("seek expects input from the start of a recorded session");
    const auto& steps = track.at("steps");
    if (steps.empty())
        return 0;
    if (std::any_of(steps.begin(), steps.end(), [](const Json& step) {
            return step.is_object() &&
                   (step.value("op", "") == "tap" ||
                    ((step.value("op", "") == "advance" || step.value("op", "") == "step") && step.at("frames") != 0));
        }))
        return InputTrack(steps).duration();
    // There may be button edges on tick zero. Validate them without
    // advancing the real simulation or dropping them from the recording.
    Json pending = steps;
    pending.push_back({{"op", "advance"}, {"frames", 1}});
    InputTrack checked(pending);
    return 0;
}
} // namespace

void Playtest::seek(const Json& track) {
    const auto expected = duration(track);
    Json script = {{"steps", track.at("steps")}};
    for (const auto* field : {"scene", "seed", "arrival"})
        if (track.contains(field))
            script[field] = track.at(field);
    if (script.contains("seed") &&
        (!script["seed"].is_number_integer() || script["seed"] < 0 || script["seed"] > UINT32_MAX))
        throw std::invalid_argument("invalid seed");
    // All storage, gameplay, physics and renderer resources belong to the
    // candidate until the target tick has actually been reached and drawn.
    Runtime probe(rt_.paths_, rt_.renderer_, true);
    probe.setViewport(rt_.width_, rt_.height_);
    Json history = Json::array(), scenes = Json::array();
    probe.sessionObserver_ = [&] {
        if (!probe.recording_)
            probe.beginRecording();
        const auto resources = currentVersions(probe);
        history.push_back({{"generation", probe.generation_},
                           {"ticks", probe.recording_->elapsed()},
                           {"stamp", sha256(resources.dump())}});
        scenes.push_back(probe.live_->scene);
    };
    const auto report = probe.replay(script, {});
    if (!report.at("ok").get<bool>()) {
        const auto& errors = report.at("errors");
        throw std::invalid_argument(errors.empty() ? "could not replay input" : errors.front().get<std::string>());
    }
    if (!probe.active() || !probe.recording_ || probe.recording_->elapsed() != expected)
        throw std::invalid_argument("session stopped before the selected tick");
    probe.present(true);
    auto versions = currentVersions(probe);
    if (open_)
        setOpen(false);
    releaseTextures();
    rt_.adoptReplay(probe);
    versions_ = std::move(versions);
    history_ = std::move(history);
    sessionScenes_ = std::move(scenes);
    pick_ = {};
    drag_.reset();
    marks_.clear();
    verified_ = false;
    resetClock_ = true;
    previousInput_ = rt_.context().input.toJson();
}

void Runtime::primeInput(const Input& initial) {
    auto& input = context().input;
    input = initial;
    input.recording_ = recording_.get();
}

void Playtest::capture(Runtime& player, Json& result, const FrameWriter& writer) {
    if (writer && writer(*player.live_->graphics, player.width_, player.height_))
        result["previewFrame"] = {
            {"format", "rgba8"}, {"origin", "top-left"}, {"width", player.width_}, {"height", player.height_}};
    else
        result["image"] = pngUrl(player.live_->graphics->capture());
}

void Playtest::remount(const Json& request, Json& result, const FrameWriter& writer) {
    // The process owner has staged a document snapshot in its private
    // data directory. The RPC only selects a scene and its arrival data.
    // Keep the old world, saves, input and media valid through first draw.
    std::optional<Assets::Trial> media;
    Runtime probe(rt_.paths_, rt_.renderer_, true);
    probe.setViewport(rt_.width_, rt_.height_);
    auto& reload = result["reload"] = Json{{"accepted", false}};
    probe.replace(request.value("scene", ""), std::nullopt, rt_.live_.get(), &reload,
                  request.value("arrival", Json::object()), &media);
    if (!probe.active() || probe.live_->project != rt_.live_->project || probe.context().width != rt_.context().width ||
        probe.context().height != rt_.context().height)
        throw std::invalid_argument("a changed project or resolution needs a new player");
    probe.beginRecording();
    probe.drawGameOnly();
    if (!probe.active())
        throw std::invalid_argument("the preview stopped before its first frame");
    if (request.value("image", false))
        capture(probe, result, writer);
    auto versions = currentVersions(probe);
    auto inputs = probe.context().input.toJson();
    auto scenes = Json::array({probe.live_->scene});
    auto history = Json::array({{{"generation", probe.generation_}, {"ticks", 0}, {"stamp", sha256(versions.dump())}}});
    if (media) {
        const bool rebuilt = probe.live_->graphics != rt_.live_->graphics;
        media->commit(rebuilt);
        if (rebuilt)
            probe.live_->preparedFiles = probe.live_->assets->count();
    }
    releaseTextures();
    rt_.adoptReplay(probe);
    versions_ = std::move(versions);
    previousInput_ = std::move(inputs);
    history_ = std::move(history);
    sessionScenes_ = std::move(scenes);
    pick_ = {};
    drag_.reset();
    marks_.clear();
    draft_.clear();
    reply_.clear();
    status_.clear();
    lastSaved_.clear();
    review_ = nullptr;
    showReview_ = after_ = verified_ = swallow_ = false;
    resetClock_ = true;
    result["reload"]["accepted"] = true;
}

Json Playtest::session(const Json& request, bool allowPreview, const FrameWriter& writer, const Inspector& inspect) {
    const auto action = request.at("action").get<std::string>();
    Json result = Json::object();
    try {
        if (action == "describe") {
            // A read-only handshake, including while the game is running.
            // The mailbox identity receipt stays independent of controls.
            if (request.contains("versions")) {
                const auto& versions = request.at("versions");
                if (!versions.is_array() || versions.empty() || versions.size() > 16 ||
                    std::any_of(versions.begin(), versions.end(),
                                [](const Json& v) { return !v.is_number_integer() || v < 1 || v > 65535; }))
                    throw std::invalid_argument("expected one to sixteen positive session protocol versions");
                if (std::find(versions.begin(), versions.end(), Json(1)) == versions.end())
                    throw std::invalid_argument("no common session protocol version (player supports 1)");
            }
            result["host"] = {{"protocol", "ifscape.session"},
                              {"version", 1},
                              {"actions", {"describe", "status", "hold", "seek", "resume", "observe"}},
                              {"observe",
                               {"gameOnly", "camera2d", "camera3d", "point", "cells", "clearFog", "onlyMotion",
                                "onlySequence", "inputTrack"}},
                              {"capture", "png"},
                              {"ownerPreview", allowPreview
                                                   ? Json::array({"primeInput", "remount", "rgba8", "entityDelta",
                                                                  "release", "poseTrace", "standby", "advanceObserve"})
                                                   : Json::array()}};
            if (rt_.live_ && rt_.live_->graphics) {
                const auto stats = rt_.live_->graphics->stats();
                if (stats.contains("device") && stats.at("device").value("path", "") == "d3d12") {
                    result["host"]["observe"].push_back("pixels");
                    result["host"]["pixels"] = {{"limit", 16},
                                                {"views", {"gameOnly", "scene", "preview"}},
                                                {"coordinates", "game"},
                                                {"schema", "ifscape.surfaces/1"},
                                                {"packing", "point-planes"}};
                }
            }
        } else if (action == "release" && allowPreview) {
            // A private preview needs the normal stop receipt but no last
            // inspection. Visible players and recordings never enter here.
            rt_.context().quit();
        } else if (action == "primeInput") {
            if (!allowPreview || !rt_.paused_ || open_ || rt_.generation_ != 1 || rt_.context().frame || ticks() ||
                !previewControls_.is_null() || !rt_.recording().at("steps").empty())
                throw std::invalid_argument("prime input only on a fresh paused hidden preview without --record");
            const auto& recording = request.at("recording");
            const InputTrack track(recording);
            previewControls_ = recording.is_object() ? recording.value("initial", Json::array()) : Json::array();
            rt_.primeInput(track.input());
        } else if (action == "resume") {
            if (!previewControls_.is_null())
                throw std::invalid_argument("seek to a full recording before taking over from an isolated preview");
            if (!rt_.live_->scriptFault.empty())
                throw std::invalid_argument("reload the failed script before resuming");
            const bool release = request.value("releaseInput", false);
            if (open_)
                setOpen(false);
            if (release)
                rt_.context().input.clear();
            rt_.paused_ = false;
            rt_.clock_.reset();
            resetClock_ = true;
        } else if (action == "hold" || action == "seek" || action == "remount") {
            if (action == "remount") {
                if (!allowPreview || !rt_.paused_ || open_ || !previewControls_.is_null())
                    throw std::invalid_argument("remount requires a paused hidden preview without a panel or --record");
                remount(request, result, writer);
            } else if (action == "seek") {
                seek(request.at("recording"));
                previewControls_ = nullptr;
            } else if (open_ && request.value("closePanel", false))
                setOpen(false);
            rt_.paused_ = true;
            result["recording"] = rt_.recording();
            if (!previewControls_.is_null())
                result["recording"]["initial"] = previewControls_;
            result["final"] = inspect ? inspect(rt_, result) : rt_.inspect();
            result["sessionScenes"] = sessionScenes_;
            auto& starts = result["sessionTicks"] = Json::array();
            for (const auto& item : history_)
                starts.push_back(item.at("ticks"));
        } else if (action == "observe" || (action == "advanceObserve" && allowPreview)) {
            const auto& query = request.at("query");
            const auto* pixels = request.contains("pixels") ? &request.at("pixels") : nullptr;
            if (action == "advanceObserve") {
                // Only an isolated player takes the fast path. Input and the
                // resulting frame share a mailbox turn. Never advance an
                // ordinary observation or accept arbitrary control commands.
                const auto& steps = request.at("steps");
                if (!rt_.paused_ || open_ || pixels || request.value("gameOnly", false) || !query.is_object() ||
                    query.contains("inputTrack") || !steps.is_array() || InputTrack(steps).duration() > 600)
                    throw std::invalid_argument("expected 1..600 input ticks in a paused private preview");
                Json batch = {{"steps", steps}};
                for (auto& step : batch.at("steps"))
                    if (step.at("op") == "advance")
                        step["op"] = "step";
                const auto replay = rt_.control(batch, {}, Runtime::Inspection::progress);
                if (!replay.at("ok").get<bool>())
                    throw std::runtime_error(replay.at("errors").at(0).get<std::string>());
                if (!replay.contains("progress"))
                    throw std::runtime_error("private replay stopped or changed scenes");
            }
            std::optional<RestoreViewport> window;
            if (pixels) {
                if (!rt_.paused_)
                    throw std::invalid_argument("pause before sampling surface pixels");
                if (!rt_.live_ || !rt_.live_->graphics)
                    throw std::invalid_argument("surface pixels require a renderer");
                if (!query.is_object() || !query.value("image", true) || query.contains("inputTrack") ||
                    query.contains("point") || query.value("onlyMotion", false) || query.value("onlySequence", false) ||
                    query.value("isolated", false))
                    throw std::invalid_argument("surface pixels require a game or scene frame");
                const auto& c = rt_.context();
                if (rt_.width_ != c.width || rt_.height_ != c.height) {
                    window.emplace(rt_, rt_.width_, rt_.height_);
                    rt_.setViewport(c.width, c.height);
                }
            }
            if (request.value("gameOnly", false)) {
                if (!query.is_object() || !query.empty())
                    throw std::invalid_argument("a game-only frame cannot include observer overrides");
                result = {{"frame", rt_.context().frame}, {"generation", rt_.generation_}};
                if (pixels)
                    result["surfaces"] =
                        playtest::samplePixels(*rt_.live_->graphics, rt_.context(), rt_.width_, rt_.height_, *pixels,
                                               [&] { rt_.drawGameOnly(false, true); });
                else
                    rt_.drawGameOnly();
            } else
                result = rt_.observe(query, pixels);
            if (query.value("image", true) && !query.contains("inputTrack") && !query.contains("point") &&
                !query.value("onlyMotion", false) && !query.value("onlySequence", false))
                capture(rt_, result, writer);
        } else if (action != "status")
            throw std::invalid_argument("unknown session action");
        result["ok"] = true;
        result["errors"] = Json::array();
    } catch (const std::exception& e) {
        Json failed = {{"ok", false}, {"errors", Json::array({e.what()})}};
        // A rolled-back candidate is different from a missing capability
        // or lost connection. The host must restore the previous snapshot.
        if (result.contains("reload"))
            failed["reload"] = std::move(result["reload"]);
        result = std::move(failed);
    }
    const auto& c = rt_.context();
    result["session"] = {{"scene", rt_.live_->scene}, {"seed", c.seed},         {"generation", rt_.generation_},
                         {"frame", c.frame},          {"ticks", ticks()},       {"paused", rt_.paused_},
                         {"opened", open_},           {"lastSaved", lastSaved_}};
    if (!previewControls_.is_null())
        result["session"]["primed"] = true;
    return result;
}
} // namespace ifscape
