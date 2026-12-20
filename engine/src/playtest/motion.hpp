#pragma once

#include "animation/rig.hpp"
#include "animation/graph_status.hpp"
#include "animation/motion_status.hpp"
#include "scene/components.hpp"
#include "core/timing.hpp"
#include <cmath>
#include <stdexcept>

// Sampling belongs to the development observer only. The player and the
// workbench use the same rig, clock increments and local-space blend.
namespace ifscape::playtest {
namespace motion {
inline Json settings(const Mesh& m) {
    return {{"animation", m.animation},
            {"time", m.time},
            {"speed", m.speed},
            {"loop", m.loop},
            {"blendAnimation", m.blendAnimation},
            {"blendTime", m.blendTime},
            {"blendSpeed", m.blendSpeed},
            {"blendLoop", m.blendLoop},
            {"blendWeight", m.blendWeight},
            {"fadeSeconds", m.fadeSeconds}};
}

inline void configure(Mesh& mesh, const Json& fields) {
    if (!fields.is_object())
        throw std::invalid_argument("expected an animation settings object");
    const auto patch = [&](const char* key, auto& value) {
        if (fields.contains(key))
            fields.at(key).get_to(value);
    };
    const auto allowed = settings(mesh);
    for (const auto& [key, value] : fields.items())
        if (!allowed.contains(key) ||
            (allowed.at(key).is_number() && (!value.is_number() || !std::isfinite(value.get<float>()))))
            throw std::invalid_argument("invalid animation setting: " + key);
    patch("animation", mesh.animation);
    patch("time", mesh.time);
    patch("speed", mesh.speed);
    patch("loop", mesh.loop);
    patch("blendAnimation", mesh.blendAnimation);
    patch("blendTime", mesh.blendTime);
    patch("blendSpeed", mesh.blendSpeed);
    patch("blendLoop", mesh.blendLoop);
    patch("blendWeight", mesh.blendWeight);
    patch("fadeSeconds", mesh.fadeSeconds);
    if (mesh.blendWeight < 0 || mesh.blendWeight > 1 || mesh.fadeSeconds < 0 ||
        (mesh.blendAnimation.empty() && (mesh.blendWeight != 0 || mesh.fadeSeconds != 0)))
        throw std::invalid_argument("invalid motion blend");
    if (!fields.empty())
        AnimationGraph3D::reset(mesh);
}

inline int tick(const Json& value) {
    if (!value.is_number_integer() || value < 0 || value > 36000)
        throw std::invalid_argument("motion tick must be an integer in 0..36000");
    return value.get<int>();
}

inline void advance(Mesh& m, int ticks) {
    // Multiplying by time would miss a frame at some loop and fade boundaries.
    for (int i = 0; i < ticks; ++i)
        m.advance(static_cast<float>(FixedClock::period));
    if (!std::isfinite(m.time) || !std::isfinite(m.blendTime))
        throw std::invalid_argument("animation time overflow");
}

inline Json xyz(const Vec3& point) {
    if (!(std::isfinite(point.x) && std::isfinite(point.y) && std::isfinite(point.z)))
        throw std::invalid_argument("invalid motion position");
    return Json::array({point.x, point.y, point.z});
}

inline Json frame(const Mat4& matrix) {
    return Json::array({xyz(Vec3(matrix[0])), xyz(Vec3(matrix[1])), xyz(Vec3(matrix[2])), xyz(Vec3(matrix[3]))});
}

inline void describe(Json& result, const animation::Rig& rig) {
    auto& clips = result["clips"] = Json::array();
    for (const auto& [name, clip] : rig.clips())
        clips.push_back({{"name", name}, {"duration", clip.duration}, {"tracks", clip.trackCount()}});
    auto& nodes = result["nodes"] = Json::array();
    // Keep glTF indices aligned with skeleton[] even if the default scene
    // excludes a branch. Only publish selectors that Context::socket accepts.
    for (size_t i = 0; i < rig.parents.size(); ++i)
        nodes.push_back(Json::array({rig.parents[i], rig.parents[i] == -2 ? "" : "#" + std::to_string(i), false}));
    for (const auto& [name, index] : rig.nodeNames) {
        const auto others = rig.ambiguous.find(index);
        if (others == rig.ambiguous.end() && name != "*" && !name.starts_with("#")) {
            if (rig.parents[index] != -2)
                nodes.at(index)[1] = name;
            continue;
        }
        const auto label = [&](size_t i) {
            if (rig.parents[i] != -2)
                result["nodeLabels"]["#" + std::to_string(i)] = name;
        };
        label(index);
        if (others != rig.ambiguous.end())
            for (const auto i : others->second)
                label(i);
    }
    for (const auto& skin : rig.skins)
        for (auto index : skin.nodes)
            if (rig.parents.at(index) != -2)
                nodes.at(index)[2] = true;
}

struct Socket {
    size_t index;
    Vec3 offset{};
};

inline std::vector<Socket> resolve(const Json& list, const animation::Rig& rig, const std::string& model) {
    if (!list.is_array() || list.size() > 2)
        throw std::invalid_argument("expected up to two named motion sockets");
    std::vector<Socket> sockets;
    for (const auto& item : list) {
        const auto name = item.at("node").get<std::string>();
        Socket socket{rig.resolve(name, model), Vec3(0)};
        if (item.contains("offset")) {
            const auto& v = item.at("offset");
            if (!v.is_array() || v.size() != 3 || !v[0].is_number() || !v[1].is_number() || !v[2].is_number())
                throw std::invalid_argument("expected a socket offset [x,y,z]");
            socket.offset = {v[0].get<float>(), v[1].get<float>(), v[2].get<float>()};
        }
        sockets.push_back(socket);
    }
    return sockets;
}
} // namespace motion

// Only the preview copy of a mesh may receive a pose. Telemetry-only requests
// skip the world copy and all GPU work, including in a step-by-step replay.
inline Json sampleMotion(const Json& args, Assets& assets, animation::Sockets& cache, const World& world, bool held,
                         World* preview) {
    const auto id = args.at("id").get<std::string>();
    const auto& entity = world.get(id);
    if (!entity.mesh || entity.mesh->model.starts_with("@"))
        throw std::invalid_argument(id + ": expected a glTF mesh");
    auto mesh = *entity.mesh;
    const auto& rig = cache.rig(assets, mesh.model);
    if (args.contains("settings"))
        motion::configure(mesh, args.at("settings"));
    for (const auto* clip : {&mesh.animation, &mesh.blendAnimation})
        if (!clip->empty() && !rig.clips().contains(*clip))
            throw std::invalid_argument(mesh.model + ": unknown animation " + *clip);
    const int tick = args.contains("tick") ? motion::tick(args.at("tick")) : 0;
    const auto root = world.matrix(id);
    Json result = {{"model", mesh.model},
                   {"tick", tick},
                   {"origin", motion::xyz(Vec3(root[3]))},
                   {"instance", entity.instance},
                   {"held", held}};
    if (args.value("info", false))
        motion::describe(result, rig);
    const auto sockets = motion::resolve(args.value("sockets", Json::array()), rig, mesh.model);
    const auto points = [&](const animation::Pose& pose) {
        auto row = Json::array();
        for (const auto& socket : sockets) {
            const auto matrix = root * pose.matrices.at(socket.index);
            row.push_back(motion::xyz(Vec3(matrix * Vec4(socket.offset, 1))));
        }
        return row;
    };
    if (args.contains("range")) {
        const auto& range = args.at("range");
        const int first = motion::tick(range.at("start")), last = motion::tick(range.at("end"));
        if (sockets.empty() || last < first || last - first > 600 ||
            rig.nodes.size() * size_t(last - first + 1) > 1500000)
            throw std::invalid_argument("motion range needs sockets and up to 601 poses / 1.5M nodes");
        auto clock = mesh;
        if (!held)
            motion::advance(clock, first);
        auto& rows = result["samples"] = Json::array();
        for (int step = first; step <= last; ++step) {
            if (held && step > first) {
                rows.push_back(Json(rows.front()));
                continue;
            }
            if (step > first)
                motion::advance(clock, 1);
            rows.push_back(points(rig.evaluate(clock)));
        }
    }
    if (!held)
        motion::advance(mesh, tick);
    result["pose"] = motion::settings(mesh);
    if (auto matched = MotionMatching3D::inspect(mesh))
        result["matching"] = animation::motionStatus(*matched);
    else if (mesh.graph)
        result["graph"] = animation::graphStatus(mesh);
    if (!mesh.layers.empty()) {
        auto& layers = result["layers"] = Json::array();
        for (const auto& layer : mesh.layers)
            layers.push_back(scene::snapshot(layer));
    }
    if (!mesh.constraints.empty()) {
        auto& list = result["constraints"] = Json::array();
        for (const auto& control : mesh.constraints)
            list.push_back(scene::snapshot(control));
    }
    const bool skeleton = args.value("skeleton", false);
    if (skeleton || !sockets.empty() || args.contains("nodeFrames")) {
        const auto pose = rig.evaluate(mesh);
        if (args.contains("nodeFrames")) {
            const auto& keys = args.at("nodeFrames");
            if (!keys.is_array() || keys.size() > 64)
                throw std::invalid_argument("nodeFrames needs up to 64 unique glTF names or #indices");
            auto& frames = result["nodeFrames"] = Json::object();
            for (const auto& key : keys) {
                const auto& name = key.get_ref<const std::string&>();
                if (name.empty() || name == "*" || frames.contains(name))
                    throw std::invalid_argument("nodeFrames needs distinct glTF node names or #indices");
                frames[name] = motion::frame(root * pose.matrices.at(rig.resolve(name, mesh.model)));
            }
        }
        if (skeleton) {
            auto& joints = result["skeleton"] = Json::array();
            for (const auto& matrix : pose.matrices)
                joints.push_back(motion::xyz(Vec3(root * matrix[3])));
        }
        result["points"] = points(pose);
    }
    if (preview) {
        if (args.value("primary", false)) {
            mesh.lodModel.clear();
            mesh.lodDistance = mesh.cullDistance = mesh.fadeDistance = mesh.nearFade = 0;
        }
        preview->get(id).mesh = std::move(mesh);
    }
    return result;
}
} // namespace ifscape::playtest
