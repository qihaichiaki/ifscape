#pragma once

#include <ifscape/motion3d.hpp>
#include <ifscape/sequence3d.hpp>
#include "scene/components.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

// Studio compiles the same sparse, independently timed channels as the game.
// A path is a one-way conversion to keys. Scrubbing never follows a second curve.
namespace ifscape::playtest {
namespace sequence {
inline Vec3 point(const Json& p) {
    if (!p.is_array() || p.size() != 3 || !std::all_of(p.begin(), p.end(), [](const auto& n) { return n.is_number(); }))
        throw std::invalid_argument("expected a 3D target");
    return {p.at(0).get<float>(), p.at(1).get<float>(), p.at(2).get<float>()};
}

inline void generate(const Json& args, const Camera3D& camera, Json& result) {
    const auto& source = args.at("path");
    const auto& points = source.is_array() ? source : source.at("points");
    if (!points.is_array() || points.size() > 128)
        throw std::invalid_argument("expected up to 128 path points");
    const auto path = Path3D::fromJson(source);
    const auto count = args.value("count", Json(24));
    if (!count.is_number_integer() || count < 2 || count > 128)
        throw std::invalid_argument("expected 2..128 generated camera keys");
    const int n = count.get<int>();
    const auto start = args.value("start", 0.0);
    const auto duration = args.value("duration", 4.0);
    if (!(duration > 0 && duration <= 86400 && std::abs(start) <= 86400))
        throw std::invalid_argument("invalid path start or duration");
    const bool fixed = args.contains("target");
    const auto target = fixed ? point(args.at("target")) : Vec3{};
    const float focus = std::max(.01f, glm::distance(camera.eye, camera.target));
    auto& keys = result["generated"] = Json::array();
    result["distance"] = path.length();
    auto xyz = [](Vec3 p) { return Json::array({p.x, p.y, p.z}); };
    for (int i = 0; i < n; ++i) {
        const double u = double(i) / (n - 1);
        const auto frame = path.at(u * path.length());
        const auto aim = fixed ? target : frame.position + frame.forward * focus;
        const auto up = fixed ? Frame3D::look(frame.position, aim - frame.position).up : frame.up;
        const Json pose = {{"eye", xyz(frame.position)}, {"target", xyz(aim)}, {"up", xyz(up)}};
        keys.push_back({{"at", start + u * duration}, {"ease", "linear"}, {"camera3d", pose}});
    }
}

inline Json snapshot(const World& world, float at) {
    Json fields = {
        {"at", at}, {"camera3d", scene::snapshot(world.camera3d)}, {"environment", scene::snapshot(world.environment)}};
    if (world.ocean)
        fields["ocean"] = scene::snapshot(*world.ocean);
    return fields;
}
} // namespace sequence

inline Json sampleSequence(const Json& args, const World& initial, World* preview = nullptr) {
    const bool path = args.contains("path");
    if (!args.is_object() || path == args.contains("keys"))
        throw std::invalid_argument("expected sequence keys or one path");
    for (const auto& [key, value] : args.items()) {
        if (key != "keys" && key != "at" && key != "times" && key != "cameraOnly" && key != "initial" &&
            key != "side" &&
            !(path && (key == "path" || key == "target" || key == "start" || key == "duration" || key == "count")))
            throw std::invalid_argument("unknown sequence option: " + key);
    }
    // If the script already applied this sequence, inheriting sparse first keys
    // from the paused world would blend a second time. Decode only the authored
    // components, while channels absent from the sequence still render live.
    std::optional<World> authored;
    if (args.contains("initial")) {
        const auto& fields = args.at("initial");
        if (!fields.is_object())
            throw std::invalid_argument("expected sequence initial components");
        Json setup = {{"name", "sequence"}, {"entities", Json::array()}};
        for (const auto& [key, value] : fields.items()) {
            if (key != "camera3d" && key != "environment" && key != "ocean")
                throw std::invalid_argument("unknown initial sequence component: " + key);
            setup[key] = value;
        }
        authored = World::fromJson(setup);
    }
    const auto& base = authored ? *authored : initial;
    Json result = Json::object();
    if (path)
        sequence::generate(args, base.camera3d, result);
    const auto& keys = path ? result.at("generated") : args.at("keys");
    if (!keys.is_array() || keys.empty() || keys.size() > 512)
        throw std::invalid_argument("expected 1..512 sequence keys");
    const Sequence3D track(base, keys);
    result["begin"] = track.begin();
    result["end"] = track.end();
    // Sampling telemetry alone must not copy a level's entities.
    World values;
    values.camera3d = initial.camera3d;
    values.environment = initial.environment;
    values.ocean = initial.ocean;
    if (args.contains("times")) {
        const auto& times = args.at("times");
        if (!times.is_array() || times.size() > 64)
            throw std::invalid_argument("expected up to 64 sequence samples");
        const bool cameraOnly = args.value("cameraOnly", false);
        auto& samples = result["samples"] = Json::array();
        for (const auto& time : times) {
            const auto at = time.get<float>();
            track.sample(values, at);
            if (cameraOnly)
                samples.push_back({{"at", at}, {"camera3d", scene::snapshot(values.camera3d)}});
            else
                samples.push_back(sequence::snapshot(values, at));
            if (const auto before = track.cutFrom(at))
                samples.back()["cutFrom"] = scene::snapshot(*before);
        }
    }
    const float at = args.value("at", track.begin());
    auto& world = preview ? *preview : values;
    track.sample(world, at);
    const auto side = args.value("side", "after");
    const auto before = track.cutFrom(at);
    if (side == "before") {
        if (!before)
            throw std::invalid_argument("side before requires an exact camera cut at the selected time");
        world.camera3d = *before;
    } else if (side != "after")
        throw std::invalid_argument("expected camera side before or after");
    if (before) {
        result["side"] = side;
        result["cutFrom"] = scene::snapshot(*before);
    }
    result.update(sequence::snapshot(world, at));
    return result;
}
} // namespace ifscape::playtest
