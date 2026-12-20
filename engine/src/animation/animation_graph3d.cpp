#include "graph.hpp"
#include "graph_state.hpp"
#include "motion_contacts.hpp"
#include "motion_database.hpp"
#include "runtime/runtime.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace animation {
std::shared_ptr<CapturedPose> capturePose(Sockets& sockets, Assets& assets, const Mesh& mesh, const Mesh* prior,
                                          double interval) {
    auto capture = std::make_shared<CapturedPose>();
    const auto& main = sockets.rig(assets, mesh.model);
    capture->main = main.basePose(mesh);
    if (prior)
        capture->drift.measure(main.basePose(*prior), capture->main, interval);
    if (!mesh.lodModel.empty() && !mesh.lodModel.starts_with("@")) {
        const auto& lod = sockets.rig(assets, mesh.lodModel);
        capture->lodModel = mesh.lodModel;
        if (!lod.clips().empty()) {
            capture->lod = lod.basePose(mesh, true);
            if (prior && prior->lodModel == mesh.lodModel)
                capture->lodDrift.measure(lod.basePose(*prior, true), capture->lod, interval);
        }
    }
    return capture;
}

AnimationTick3D Graph::State::tick(const Values& values, double seconds, std::optional<double> cursor) const {
    AnimationTick3D result;
    result.seconds = seconds;
    result.speed = speed.value(values);
    result.rate = rate.value(values);
    // An entry parameter seeds the cursor once. Later input changes must
    // never seek a playing clip or override a sync/resume bookmark.
    if (cursor)
        result.phase = *cursor;
    else if (phase) {
        result.phase = phase->value(values);
        if (result.phase < 0 || result.phase > 1)
            throw std::invalid_argument("states." + name + ".phase: expected [0,1], got " +
                                        std::to_string(result.phase));
    } else
        result.phase = !loop && result.rate < 0 ? 1. : 0.;
    if (distance)
        result.distance = distance->value(values);
    return result;
}

bool Graph::Test::matches(const Values& values) const {
    const double value = values[input];
    switch (op) {
    case Equal:
        return value == expected;
    case Above:
        return value > expected;
    case AtLeast:
        return value >= expected;
    case Below:
        return value < expected;
    case AtMost:
        return value <= expected;
    }
    return false;
}

bool Graph::Rule::matches(const AnimationGraphFrame3D& frame, const Values& values) const {
    if (frame.elapsed + 1.e-12 < after || (finished && !frame.finished))
        return false;
    if (!marker.empty() &&
        std::none_of(frame.events.begin(), frame.events.end(), [&](const auto& event) { return marker == event.name; }))
        return false;
    return std::all_of(tests.begin(), tests.end(), [&](const Test& test) { return test.matches(values); });
}

namespace {
double weightAt(double seconds, double duration) {
    if (duration <= 0 || seconds >= duration)
        return 1;
    const double t = std::max(0., seconds / duration);
    return t * t * (3 - 2 * t);
}

std::shared_ptr<const AnimationTransition3D> evidence(const Graph& graph, const GraphState& playback,
                                                      const Graph::Rule& rule, const Graph::Values& values,
                                                      double startPhase, const MatchPlayback* matching,
                                                      bool interrupted) {
    auto info = std::make_shared<AnimationTransition3D>();
    info->rule = rule.name;
    info->from = matching ? matching->frame.clip : playback.frame.state;
    info->to = graph.states[rule.target].name;
    info->fromPhase = matching ? matching->frame.phase : playback.frame.phase;
    info->fromSeconds = matching ? matching->frame.elapsed : playback.frame.elapsed;
    info->finished = playback.frame.finished;
    info->startPhase = startPhase;
    info->duration = rule.fade;
    info->minEventWeight = rule.minEventWeight;
    info->inertial = rule.inertial;
    info->interrupted = interrupted;
    for (const auto& test : rule.tests) {
        const auto& input = graph.inputs[test.input];
        const auto value = values[test.input];
        info->inputs[input.name] = input.boolean ? Json(bool(value)) : Json(value);
    }
    if (!rule.marker.empty())
        for (const auto& event : playback.frame.events)
            if (rule.marker == event.name) {
                info->event = event;
                break;
            }
    return info;
}

AnimationFrame3D advance(const Graph::State& state, Mesh& mesh, const AnimationTick3D& tick) {
    try {
        return state.player.step(mesh, tick);
    } catch (const std::exception& e) {
        throw std::invalid_argument("states." + state.name + ": " + e.what());
    }
}

Mesh atCursor(const Graph& graph, size_t state, AnimationTick3D tick, const std::string& lodModel) {
    Mesh prior;
    prior.model = graph.model;
    prior.lodModel = lodModel;
    tick.seconds = 0;
    if (tick.distance)
        tick.distance = 0;
    advance(graph.states[state], prior, tick);
    return prior;
}

std::shared_ptr<const CapturedPose> inertialSource(Sockets& sockets, Assets& assets, const Graph& graph,
                                                   const Mesh& mesh, const GraphState& playback, bool fresh) {
    if (fresh)
        return capturePose(sockets, assets, atCursor(graph, playback.current, playback.tick, mesh.lodModel));
    if (!playback.history || playback.tick.seconds < 1.e-6)
        return capturePose(sockets, assets, mesh);
    const auto& cursor = *playback.history;
    auto previous = atCursor(graph, cursor.state, cursor.tick, cursor.lodModel);
    if (cursor.transition) {
        previous.graph = std::make_shared<GraphState>();
        previous.graph->transition = cursor.transition;
    }
    return capturePose(sockets, assets, mesh, &previous, playback.tick.seconds);
}

std::shared_ptr<const CapturedPose> matchSource(Sockets& sockets, Assets& assets, const Mesh& mesh,
                                                const MatchPlayback& match, bool inertial) {
    if (!inertial || mesh.graph->transition || !match.frame.rate)
        return capturePose(sockets, assets, mesh);
    // Estimate the tangent on this exact source clip. A fresh graph has
    // no prior graph cursor, and a bidirectional loop can run backwards.
    constexpr double interval = 1. / 120;
    auto prior = mesh;
    const auto& clip = match.owner->clips[match.current];
    prior.time = float(clip.clock(match.frame.time - interval * match.frame.rate));
    return capturePose(sockets, assets, mesh, &prior, interval);
}

void continueSource(PoseTransition& source, const Graph::State& state, const std::string& model, AnimationTick3D& tick,
                    double seconds) {
    // Extrapolate the last accepted travel rate. New inputs and all gameplay
    // outputs (events, root motion) belong exclusively to the incoming state.
    if (tick.distance && tick.seconds != seconds)
        tick.distance = tick.seconds > 0 ? *tick.distance * (seconds / tick.seconds) : 0.;
    tick.seconds = seconds;
    Mesh sample;
    sample.model = model;
    tick.phase = advance(state, sample, tick).phase;
    source.animation = std::move(sample.animation);
    source.blendAnimation = std::move(sample.blendAnimation);
    source.time = sample.time;
    source.blendTime = sample.blendTime;
    source.blendWeight = sample.blendWeight;
    source.loop = sample.loop;
    source.blendLoop = sample.blendLoop;
}
} // namespace
} // namespace animation

AnimationGraph3D::AnimationGraph3D(const Context& c, const std::string& model, const Json& data) {
    if (!c.session_)
        throw std::logic_error("animationGraph3D requires an active session");
    try {
        graph_ = std::make_shared<animation::Graph>(c, model, data);
    } catch (const std::exception& e) {
        throw std::invalid_argument("animationGraph3D (" + model + "): " + e.what());
    }
}

size_t AnimationGraph3D::size() const {
    return graph_->keys;
}

std::optional<AnimationGraphFrame3D> AnimationGraph3D::inspect(const Mesh& mesh) {
    if (!mesh.graph || !mesh.graph->owner || mesh.graph->owner->model != mesh.model)
        return {};
    return mesh.graph->frame;
}

AnimationGraphFrame3D AnimationGraph3D::step(const Context& c, Mesh& mesh, const Json& inputs, double seconds) const {
    using namespace animation;
    const auto& graph = *graph_;
    if (!c.session_ || mesh.model != graph.model)
        throw std::invalid_argument("animationGraph3D requires an active session and model " + graph.model);
    if (!(seconds >= 0 && std::isfinite(seconds)))
        throw std::invalid_argument("animationGraph3D seconds must be finite and non-negative");
    if (c.frozen)
        seconds = 0;
    const auto values = graph.read(inputs);
    const bool fresh = !mesh.graph || mesh.graph->owner != graph_;
    const auto* match = fresh && mesh.graph && mesh.graph->matching && mesh.graph->matching->owner->model == mesh.model
                            ? mesh.graph->matching.get()
                            : nullptr;
    if (!fresh && seconds == 0) {
        auto frame = mesh.graph->frame;
        frame.entered = false;
        frame.events.clear();
        frame.suppressedEvents = 0;
        frame.cycles = 0;
        frame.rootDelta = Vec3(0);
        frame.yawDelta = 0;
        return frame;
    }

    // World/mesh copies (snapshots, undo, replay) can share playback until
    // either side ticks. A normal character keeps the same allocation.
    std::shared_ptr<GraphState> playback;
    if (fresh) {
        playback = std::make_shared<GraphState>();
        playback->owner = graph_;
        playback->bookmarks.resize(graph.states.size(), -1.);
        playback->current = graph.initial;
        const auto& node = graph.states[graph.initial];
        playback->tick = node.tick(values, seconds);
        playback->frame.state = node.name;
        playback->frame.phase = playback->tick.phase;
        if (match)
            playback->correction = mesh.graph->correction;
    } else
        playback = mesh.graph.use_count() == 1 ? mesh.graph : std::make_shared<GraphState>(*mesh.graph);

    // Decide at a fixed-step boundary so endpoint markers are delivered in
    // full before a completion or marker rule can change event ownership.
    const auto& old = playback->frame;
    const Graph::Rule* selected = nullptr;
    if (seconds > 0 && (!playback->transition || playback->interruptible))
        for (const auto index : graph.states[playback->current].rules)
            if (graph.rules[index].matches(old, values)) {
                selected = &graph.rules[index];
                break;
            }

    // A direct graph entry has no fired rule. Use the outgoing database
    // fade, unless a rule explicitly set its own duration or requested a cut.
    std::optional<Graph::Rule> entry;
    if (match && !selected) {
        auto& edge = entry.emplace();
        edge.target = graph.initial;
        edge.fade = match->owner->fade;
        selected = &edge;
    }
    const size_t current = selected ? selected->target : playback->current;
    const auto& node = graph.states[current];
    std::optional<double> continuedPhase;
    if (!selected || selected->entry == Graph::Rule::Sync)
        continuedPhase = old.phase;
    else if (selected->entry == Graph::Rule::Resume && playback->bookmarks[current] >= 0)
        continuedPhase = playback->bookmarks[current];
    auto tick = node.tick(values, seconds, continuedPhase);
    if (node.loop && tick.phase == 1)
        tick.phase = 0;

    AnimationGraphFrame3D frame;
    frame.state = node.name;
    frame.entered = seconds > 0 && (selected || old.elapsed == 0);
    frame.elapsed = (selected ? 0. : old.elapsed) + seconds;
    frame.lastTransition = selected ? evidence(graph, *playback, *selected, values, tick.phase, match,
                                               (match ? mesh.graph->transition : playback->transition) != nullptr)
                                    : old.lastTransition;
    auto outgoing = selected ? playback->tick : playback->outgoing;
    const size_t previous = selected ? playback->current : playback->previous;
    std::shared_ptr<PoseTransition> transition;
    if ((selected || playback->transition) && frame.elapsed + 1.e-12 < frame.lastTransition->duration) {
        transition = std::make_shared<PoseTransition>();
        transition->weight = frame.fadeWeight = float(weightAt(frame.elapsed, frame.lastTransition->duration));
        if (match) {
            transition->capture =
                matchSource(c.session_->sockets, *c.session_->assets, mesh, *match, selected->inertial);
        } else if (selected && selected->inertial) {
            transition->capture =
                inertialSource(c.session_->sockets, *c.session_->assets, graph, mesh, *playback, fresh);
        } else if (selected && playback->transition) {
            // A nested chain of interrupted fades would grow unbounded.
            // Collapse the visible base once, excluding all gameplay overlays.
            transition->capture = capturePose(c.session_->sockets, *c.session_->assets, mesh);
        } else if (!selected && playback->transition->capture)
            transition->capture = playback->transition->capture;
        else
            continueSource(*transition, graph.states[previous], mesh.model, outgoing, seconds);
        if (frame.lastTransition->inertial)
            transition->drift = PoseDrift::progress(frame.elapsed);
        if (playback->correction)
            transition->sourceContact = selected ? playback->correction->weight : playback->transition->sourceContact;
    }

    // Player validation precedes all writes. Failing samples leave the mesh,
    // bookmarks, transition and latest successful evidence intact.
    static_cast<AnimationFrame3D&>(frame) = advance(node, mesh, tick);
    // Contact correction follows the matching pose into the fade. It is
    // applied after layers, before the caller's foot placement constraints.
    if (playback->correction) {
        if (!transition)
            playback->correction.reset();
        else {
            if (playback->correction.use_count() > 1)
                playback->correction = std::make_shared<MotionCorrection>(*playback->correction);
            playback->correction->weight = transition->sourceContact * (1 - frame.fadeWeight);
        }
    }
    // Compare at the marker crossing, even when this tick finishes the fade.
    // A frame-end threshold would let early footsteps through on long ticks.
    if (const auto& edge = frame.lastTransition; edge && edge->minEventWeight > 0)
        frame.suppressedEvents = std::erase_if(frame.events, [&](const auto& event) {
            const double at = (frame.elapsed - seconds) + event.fraction * seconds;
            return weightAt(at, edge->duration) + 1.e-12 < edge->minEventWeight;
        });
    if (graph.hasInertia && !fresh) {
        if (!playback->history || playback->history.use_count() != 1)
            playback->history = std::make_shared<GraphHistory>();
        auto& cursor = *playback->history;
        cursor.state = playback->current;
        cursor.tick = playback->tick;
        cursor.lodModel = mesh.lodModel;
        cursor.transition = playback->transition;
    }
    if (selected) {
        playback->bookmarks[previous] = old.phase;
        playback->interruptible = selected->interruptible;
    }
    playback->current = current;
    playback->previous = previous;
    playback->outgoing = outgoing;
    playback->tick = tick;
    playback->tick.phase = frame.phase;
    playback->transition = std::move(transition);
    playback->frame = frame;
#ifndef IFSCAPE_RELEASE
    playback->evaluatedAt = c.frame;
#endif
    mesh.graph = std::move(playback);
    return frame;
}
} // namespace ifscape
