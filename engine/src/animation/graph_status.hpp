#pragma once
#include <ifscape/animation_graph3d.hpp>

// Shared between Lua and the development observer. Querying a frame never
// advances gameplay or reevaluates graph conditions.
namespace ifscape::animation {
inline Json eventStatus(const AnimationEvent3D& event) {
    Json value;
    value["name"] = event.name;
    value["tag"] = event.tag;
    value["phase"] = event.phase;
    value["fraction"] = event.fraction;
    return value;
}
inline Json eventsStatus(const auto& frame) {
    auto events = Json::array();
    events.get_ref<Json::array_t&>().reserve(frame.events.size());
    for (const auto& event : frame.events)
        events.push_back(eventStatus(event));
    return events;
}
inline Json frameStatus(const Mesh& mesh, const AnimationFrame3D& frame) {
    // Direct writes avoid constructing a temporary two-element JSON array
    // for every field of every animated character on every tick.
    Json value;
    value["phase"] = frame.phase;
    value["cycles"] = frame.cycles;
    value["finished"] = frame.finished;
    value["hasRootMotion"] = frame.hasRootMotion;
    value["hasVerticalRootMotion"] = frame.hasVerticalRootMotion;
    value["rootDelta"] = {frame.rootDelta.x, frame.rootDelta.y, frame.rootDelta.z};
    value["yawDelta"] = frame.yawDelta;
    value["duration"] = frame.duration;
    value["stride"] = frame.stride;
    if (!frame.stance.empty())
        value["stance"] = frame.stance;
    value["weight"] = mesh.blendWeight;
    value["events"] = eventsStatus(frame);
    return value;
}
inline Json graphStatus(const Mesh& mesh, const AnimationGraphFrame3D& frame) {
    auto value = frameStatus(mesh, frame);
    value["state"] = frame.state;
    value["elapsed"] = frame.elapsed;
    value["entered"] = frame.entered;
    value["fadeWeight"] = frame.fadeWeight;
    value["suppressedEvents"] = frame.suppressedEvents;
    value["clip"] = mesh.animation;
    value["time"] = mesh.time;
    value["blendClip"] = mesh.blendAnimation;
    value["blendTime"] = mesh.blendTime;
    if (frame.lastTransition) {
        const auto& edge = *frame.lastTransition;
        auto& last = value["lastTransition"];
        last["rule"] = edge.rule;
        last["from"] = edge.from;
        last["to"] = edge.to;
        last["inputs"] = edge.inputs;
        last["fromPhase"] = edge.fromPhase;
        last["fromSeconds"] = edge.fromSeconds;
        last["startPhase"] = edge.startPhase;
        last["duration"] = edge.duration;
        last["blend"] = edge.inertial ? "inertial" : "crossfade";
        last["minEventWeight"] = edge.minEventWeight;
        last["interrupted"] = edge.interrupted;
        last["finished"] = edge.finished;
        if (edge.event)
            last["event"] = eventStatus(*edge.event);
    }
    return value;
}
inline Json graphStatus(const Mesh& mesh) {
    if (auto frame = AnimationGraph3D::inspect(mesh))
        return graphStatus(mesh, *frame);
    return nullptr;
}
} // namespace ifscape::animation
