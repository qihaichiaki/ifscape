#pragma once
#include <ifscape/motion_matching3d.hpp>
#include "graph_status.hpp"

namespace ifscape::animation {
inline Json motionStatus(const MotionMatchFrame3D& frame, bool full = true) {
    Json value;
    value["clip"] = frame.clip;
    value["time"] = frame.time;
    value["phase"] = frame.phase;
    value["changed"] = frame.changed;
    value["searched"] = frame.searched;
    value["fadeWeight"] = frame.fadeWeight;
    value["strideScale"] = frame.strideScale;
    value["rate"] = frame.rate;
    value["support"] = {frame.support.x, frame.support.y};
    value["contactWeight"] = frame.contactWeight;
    value["events"] = eventsStatus(frame);
    value["suppressedEvents"] = frame.suppressedEvents;
    value["rootDelta"] = {frame.rootDelta.x, frame.rootDelta.y, frame.rootDelta.z};
    value["yawDelta"] = frame.yawDelta;
    if (!full)
        return value;
    value["from"] = frame.from;
    value["duration"] = frame.duration;
    value["elapsed"] = frame.elapsed;
    if (frame.contactWeight > 0)
        for (auto delta : frame.footOffsets)
            value["footOffsets"].push_back({delta.x, delta.y});
    const auto& record = frame.decision;
    auto& evidence = value["decision"];
    evidence["reason"] = record.reason;
    evidence["row"] = record.row;
    evidence["observed"] = record.observed;
    evidence["evaluated"] = record.evaluated;
    evidence["pruned"] = record.pruned;
    evidence["bias"] = record.bias;
    const auto cost = [](const MotionCost3D& item) {
        Json data;
        data["pose"] = item.pose;
        data["velocity"] = item.velocity;
        data["path"] = item.path;
        data["facing"] = item.facing;
        data["total"] = item.total();
        return data;
    };
    evidence["selected"] = cost(record.selected);
    if (record.continuing)
        evidence["continuing"] = cost(*record.continuing);
    for (auto v : record.desired)
        evidence["desired"].push_back({v.x, v.y, v.z});
    for (auto v : record.matched)
        evidence["matched"].push_back({v.x, v.y, v.z});
    return value;
}
inline Json motionStatus(const Mesh& mesh) {
    if (auto frame = MotionMatching3D::inspect(mesh))
        return motionStatus(*frame);
    return nullptr;
}
} // namespace ifscape::animation
