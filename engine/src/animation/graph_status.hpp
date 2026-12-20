#pragma once
#include <ifscape/animation_graph3d.hpp>

// Shared between Lua and the development observer. Querying a frame never
// advances gameplay or reevaluates graph conditions.
namespace ifscape::animation {
inline Json eventStatus(const AnimationEvent3D& event) {
    return {{"name", event.name}, {"tag", event.tag}, {"phase", event.phase}, {"fraction", event.fraction}};
}
inline Json frameStatus(const Mesh& mesh, const AnimationFrame3D& frame) {
    auto events = Json::array();
    for (const auto& event : frame.events)
        events.push_back(eventStatus(event));
    return {{"phase", frame.phase},
            {"cycles", frame.cycles},
            {"finished", frame.finished},
            {"hasRootMotion", frame.hasRootMotion},
            {"rootDelta", {frame.rootDelta.x, frame.rootDelta.y, frame.rootDelta.z}},
            {"yawDelta", frame.yawDelta},
            {"duration", frame.duration},
            {"stride", frame.stride},
            {"weight", mesh.blendWeight},
            {"events", std::move(events)}};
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
        last = {{"rule", edge.rule},
                {"from", edge.from},
                {"to", edge.to},
                {"inputs", edge.inputs},
                {"fromPhase", edge.fromPhase},
                {"fromSeconds", edge.fromSeconds},
                {"startPhase", edge.startPhase},
                {"duration", edge.duration},
                {"minEventWeight", edge.minEventWeight},
                {"interrupted", edge.interrupted},
                {"finished", edge.finished}};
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
