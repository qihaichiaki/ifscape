#include "pose_trace.hpp"

#include "animation/foot_contact.hpp"
#include "animation/graph_state.hpp"
#include "animation/graph_status.hpp"
#include "animation/motion_database.hpp"
#include "scene/surface_status.hpp"
#include <ifscape/motion_matching3d.hpp>
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
void check(bool ok, const std::string& message) {
    if (!ok)
        throw std::invalid_argument("trace.pose: " + message);
}

std::string name(const Json& value) {
    check(value.is_string(), "expected a name");
    const auto& key = value.get_ref<const std::string&>();
    check(!key.empty() && key.size() <= 256 && key.find('\0') == std::string::npos, "expected a name of 1..256 bytes");
    return key;
}

Vec3 offset(const Json& value) {
    check(value.is_array() && value.size() == 3, "expected a joint-local point");
    Vec3 p;
    for (int i = 0; i < 3; ++i) {
        check(value[i].is_number() && std::isfinite(value[i].get<float>()), "invalid probe coordinate");
        p[i] = value[i].get<float>();
    }
    return p;
}

// Retain 10 micrometre resolution without expanding every float to 17 digits.
double rounded(float value) {
    return std::round(double(value) * 100000.) / 100000.;
}
Json point(Vec3 p) {
    return {rounded(p.x), rounded(p.y), rounded(p.z)};
}

// Undo carrier motion but keep world units. In particular the size of a
// scaled deck must not divide the apparent distance travelled on top of it.
Json relative(const Mat4& root, Vec3 p) {
    const auto basis = glm::mat3(root);
    Vec3 lengths(glm::length(basis[0]), glm::length(basis[1]), glm::length(basis[2]));
    const auto at = glm::inverse(basis) * (p - Vec3(root[3])) * lengths;
    if (!std::isfinite(glm::dot(at, at)))
        return nullptr;
    return point(at);
}

void playback(Json& out, const Mesh& mesh, uint64_t frame, bool held) {
    out["clip"] = mesh.animation;
    out["time"] = mesh.time;
    if (!mesh.blendAnimation.empty()) {
        out["blendClip"] = mesh.blendAnimation;
        out["blendTime"] = mesh.blendTime;
        out["weight"] = mesh.blendWeight;
    }
    for (const auto& layer : mesh.layers)
        out["layers"].push_back(
            {{"clip", layer.animation}, {"root", layer.root}, {"time", layer.time}, {"weight", layer.weight}});
    if (!mesh.graph)
        return;
    const bool evaluated = !held && mesh.graph->evaluatedAt == frame;
    out["evaluated"] = evaluated;
    if (auto graph = AnimationGraph3D::inspect(mesh)) {
        out["state"] = graph->state;
        out["phase"] = graph->phase;
        out["fadeWeight"] = graph->fadeWeight;
        if (graph->lastTransition && graph->fadeWeight < 1)
            out["fading"] = graph->lastTransition->rule;
        if (!evaluated)
            return;
        if (!graph->events.empty())
            out["events"] = animation::eventsStatus(*graph);
        if (graph->suppressedEvents)
            out["suppressed"] = graph->suppressedEvents;
        if (graph->entered && graph->lastTransition) {
            const auto& edge = *graph->lastTransition;
            out["transition"] = {{"rule", edge.rule},
                                 {"from", edge.from},
                                 {"to", edge.to},
                                 {"duration", edge.duration},
                                 {"interrupted", edge.interrupted},
                                 {"blend", edge.inertial ? "inertial" : "crossfade"}};
        }
    } else if (auto match = MotionMatching3D::inspect(mesh)) {
        out["phase"] = match->phase;
        out["fadeWeight"] = match->fadeWeight;
        if (evaluated && !match->events.empty())
            out["events"] = animation::eventsStatus(*match);
        if (evaluated && match->suppressedEvents)
            out["suppressed"] = match->suppressedEvents;
        if (evaluated && match->changed) {
            // The clip may last seconds. Only the source fade describes
            // this transition, and the first pose can be a direct cut.
            const double fade = match->from.empty() ? 0. : mesh.graph->matching->owner->fade;
            out["transition"] = {{"from", match->from}, {"to", match->clip}, {"duration", fade}, {"blend", "match"}};
        }
    }
}
} // namespace

PoseTrace::PoseTrace(const Json& spec) {
    check(spec.is_object() && spec.contains("entity"), "expected an entity");
    for (const auto& [key, _] : spec.items())
        check(key == "entity" || key == "joints" || key == "probes" || key == "mask", "unknown field " + key);
    id_ = name(spec.at("entity"));
    if (spec.contains("mask")) {
        const auto& value = spec.at("mask");
        check(value.is_number_integer() && value >= 1 && value <= 65535, "expected a ground mask in 1..65535");
        mask_ = value.get<uint16_t>();
    }
    inferJoints_ = !spec.contains("joints");
    inferProbes_ = !spec.contains("probes");
    if (!inferJoints_) {
        const auto& list = spec.at("joints");
        check(list.is_array() && list.size() <= 32, "expected up to 32 joints");
        for (const auto& value : list) {
            auto key = name(value);
            auto& joints = explicit_.joints;
            check(std::find(joints.begin(), joints.end(), key) == joints.end(), "duplicate joint " + key);
            joints.push_back(std::move(key));
        }
    }
    if (!inferProbes_) {
        const auto& groups = spec.at("probes");
        check(groups.is_object(), "expected a dictionary of contact groups");
        for (const auto& [group, points] : groups.items()) {
            check(points.is_object() && !points.empty(), "expected named points in " + group);
            for (const auto& [label, p] : points.items()) {
                check(explicit_.probes.size() < 16, "expected up to 16 contact points");
                check(p.is_object() && p.contains("node") && p.size() == 1 + p.count("offset"),
                      "each contact needs a node and optional offset");
                explicit_.probes.push_back({name(group), name(label), name(p.at("node")),
                                            p.contains("offset") ? offset(p.at("offset")) : Vec3(0)});
            }
        }
    }
}

PoseTrace::Layout PoseTrace::layout(const Entity& actor) const {
    auto result = explicit_;
    if ((!inferJoints_ && !inferProbes_) || !actor.properties.contains("locomotion"))
        return result;
    const auto& config = actor.properties.at("locomotion");
    if (!config.is_object() || !config.contains("schema") || config.at("schema") != "ifscape.locomotion/1")
        return result;
    const auto select = [&](const Json& obj, const char* key) {
        if (!inferJoints_ || !obj.contains(key))
            return;
        const auto node = name(obj.at(key));
        if (std::find(result.joints.begin(), result.joints.end(), node) == result.joints.end())
            result.joints.push_back(node);
    };
    select(config, "pelvis");
    select(config, "impact");
    if (!config.contains("feet"))
        return result;
    const auto& feet = config.at("feet");
    check(feet.is_array() && feet.size() == 2, "expected left and right locomotion feet");
    for (const auto& f : feet) {
        for (const auto* key : {"hip", "knee", "ankle", "toe"})
            select(f, key);
        if (inferProbes_) {
            const auto ankle = name(f.at("ankle"));
            const auto toe = f.contains("toe") ? name(f.at("toe")) : ankle;
            for (std::string key : {"heel", "ball", "tip"})
                result.probes.push_back({toe, key, key == "tip" ? toe : ankle, offset(f.at(key))});
        }
    }
    return result;
}

Json PoseTrace::sample(const Context& c, bool held) const {
    const auto& entities = c.world.entities();
    const auto actor = entities.find(id_);
    if (actor == entities.end())
        return {{"missing", "entity"}};
    const auto& e = actor->second;
    if (!e.mesh || e.mesh->model.starts_with("@"))
        return {{"missing", "model"}};
    const auto& mesh = *e.mesh;
    const auto root = c.world.matrix(id_);
    Json out = {{"model", mesh.model}, {"instance", e.instance}, {"position", point(Vec3(root[3]))}};
    playback(out, mesh, c.frame, held);
    const auto settings = layout(e);
    // No resource references survive this call. Reuse each solved node
    // across the joint track, two heel contacts and the independent toe.
    std::map<std::string, Mat4> sockets;
    const auto world = [&](const std::string& node, Vec3 p) {
        auto it = sockets.find(node);
        if (it == sockets.end())
            it = sockets.emplace(node, c.socket(id_, node)).first;
        return Vec3(it->second * Vec4(p, 1));
    };
    for (const auto& joint : settings.joints) {
        const auto p = world(joint, Vec3(0));
        out["joints"][joint] = {{"world", point(p)}, {"local", relative(root, p)}};
    }
    auto mask = mask_.value_or(65535);
    if (!mask_ && c.config.contains("motion")) {
        const auto& motion = c.config.at("motion");
        if (motion.contains("mask")) {
            const auto& value = motion.at("mask");
            if (value.is_number_integer() && value >= 1 && value <= 65535)
                mask = value.get<uint16_t>();
        }
    }
    // Only a marker with a matching probe group needs full surface data.
    // Reuse the solved pose and diagnostic rays, including on a moving deck.
    std::map<std::string_view, std::optional<FootContact3D>> contacts;
    const auto events = out.find("events");
    if (events != out.end())
        for (const auto& event : *events)
            contacts.try_emplace(event.at("tag").get_ref<const std::string&>());
    for (const auto& probe : settings.probes) {
        const auto p = world(probe.node, probe.offset);
        auto& probeInfo = out["probes"][probe.tag][probe.name];
        probeInfo["world"] = point(p);
        auto hit = c.raycast(p + Vec3(0, .25f, 0), Vec3(0, -1, 0), .75f, id_, mask);
        if (!hit || hit->normal.y <= 0 || !entities.contains(hit->id))
            continue;
        probeInfo["floor"] = hit->id;
        probeInfo["gap"] = rounded(p.y - hit->point.y);
        probeInfo["anchor"] = relative(c.world.matrix(hit->id), hit->point);
        if (auto step = contacts.find(probe.tag); step != contacts.end())
            animation::considerContact(step->second, {}, probe.name, p, std::move(*hit));
    }
    if (events != out.end())
        for (auto& event : *events) {
            auto& step = contacts.at(event.at("tag").get_ref<const std::string&>());
            if (!step)
                continue;
            step->localPoint = c.world.localPoint(step->hit.id, step->hit.point);
            event["contact"] = scene::footContact(*step);
        }
    return out;
}
} // namespace ifscape
