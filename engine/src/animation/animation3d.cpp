#include <ifscape/animation3d.hpp>
#include "runtime/runtime.hpp"
#include "root_motion.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <span>
#include <stdexcept>

namespace ifscape {
namespace {
constexpr size_t maxSync = 32;

// Both axes start at 0 and end at 1. Preserve full cycles so reverse,
// multi-loop ticks and event fractions use the very same piecewise map.
double remap(std::span<const double> from, std::span<const double> to, double phase) {
    const double whole = std::floor(phase);
    const double inner = phase - whole;
    if (inner == 0 || inner == 1)
        return whole + inner;
    const auto i = size_t(std::upper_bound(from.begin(), from.end(), inner) - from.begin()) - 1;
    return whole + std::lerp(to[i], to[i + 1], (inner - from[i]) / (from[i + 1] - from[i]));
}

void fields(const Json& data, std::initializer_list<std::string_view> keys) {
    if (!data.is_object())
        throw std::invalid_argument("expected an animation object");
    for (const auto& [key, value] : data.items())
        if (std::find(keys.begin(), keys.end(), key) == keys.end())
            throw std::invalid_argument("unknown animation field: " + key);
}
const std::string& label(const Json& data, const char* key) {
    const auto& value = data.at(key).get_ref<const std::string&>();
    if (value.empty() || value.size() > 256 || value.find('\0') != value.npos)
        throw std::invalid_argument(std::string(key) + " needs 1..256 bytes");
    return value;
}
double number(const Json& value) {
    if (!value.is_number() || !std::isfinite(value.get<float>()))
        throw std::invalid_argument("expected a finite animation value");
    return value.get<double>();
}
double unit(const Json& value, bool loop) {
    const double phase = number(value);
    if (phase < 0 || phase > 1 || (loop && phase == 1))
        throw std::invalid_argument(loop ? "expected phase in [0,1)" : "expected phase in [0,1]");
    return phase;
}
} // namespace

const animation::Rig& AnimationPlayer3D::source(const Context& c, const std::string& model) {
    if (!c.session_)
        throw std::logic_error("animation3D requires an active session");
    if (model.empty() || model.starts_with("@"))
        throw std::invalid_argument("animation3D requires a glTF model");
    return c.session_->sockets.rig(*c.session_->assets, model);
}

AnimationPlayer3D::AnimationPlayer3D(const Context& c, const std::string& model, const Json& profile) : model_(model) {
    fields(profile, {"loop", "sync", "clips", "events"});
    loop_ = profile.value("loop", true);
    if (profile.contains("sync")) {
        const auto& points = profile.at("sync");
        if (!points.is_array() || points.empty() || points.size() > maxSync)
            throw std::invalid_argument("expected 1..32 sync phases");
        for (const auto& point : points) {
            const auto phase = unit(point, true);
            if (sync_.empty() ? phase != 0 : phase <= sync_.back())
                throw std::invalid_argument("sync phases must start at zero and increase");
            sync_.push_back(phase);
        }
    } else
        sync_.push_back(0);
    sync_.push_back(1);

    const auto& clips = profile.at("clips");
    if (!clips.is_array() || clips.empty() || clips.size() > 64)
        throw std::invalid_argument("expected 1..64 animation clips");
    const auto& rig = source(c, model);
    for (const auto& data : clips) {
        fields(data, {"clip", "speed", "sync", "midStride", "stance"});
        const auto& name = label(data, "clip");
        const auto speed = data.contains("speed") ? number(data.at("speed")) : 0.;
        if (!clips_.empty() && speed <= clips_.back().speed)
            throw std::invalid_argument("animation speeds must increase at clip " + name);
        const auto found = rig.clips().find(name);
        if (found == rig.clips().end())
            throw std::invalid_argument(model + ": missing animation " + name);
        const double duration = found->second.duration;
        if (!(duration > 0 && std::isfinite(duration)))
            throw std::invalid_argument(model + ": invalid duration for " + name);
        Clip clip{name, speed, duration, {}, found->second.root};
        if (!data.contains("sync"))
            clip.sync = sync_;
        else {
            const auto& points = data.at("sync");
            if (!points.is_array() || points.size() + 1 != sync_.size())
                throw std::invalid_argument(name + ": expected one clip phase per sync phase");
            // Unwrap a rotated cycle such as (.8, .3) to (.8, 1.3, 1.8).
            for (const auto& point : points) {
                auto p = unit(point, true);
                if (!loop_ && clip.sync.empty() && p != 0)
                    throw std::invalid_argument(name + ": one-shot sync must start at zero");
                if (!clip.sync.empty()) {
                    if (loop_ && p < clip.sync.front())
                        p += 1;
                    if (p <= clip.sync.back())
                        throw std::invalid_argument(name + ": sync points must follow playback order");
                }
                clip.sync.push_back(p);
            }
            clip.sync.push_back(clip.sync.front() + 1);
        }
        if (data.contains("stance")) {
            const auto& spans = data.at("stance");
            if (!loop_ || speed < 0 || !spans.is_array() || spans.size() + 1 != sync_.size())
                throw std::invalid_argument(name + ": expected one stance per marker on a non-negative loop");
            for (const auto& span : spans)
                clip.stance.push_back(unit(span, false));
        }
        if (!clips_.empty() && clip.stance.size() != clips_.front().stance.size())
            throw std::invalid_argument("specify stance on every clip or none");
        clips_.push_back(std::move(clip));
    }
    for (size_t i = 0; i < clips_.size(); ++i) {
        if (!clips[i].contains("midStride"))
            continue;
        if (i + 1 == clips_.size() || clips_[i].speed <= 0 || clips_.front().speed < 0)
            throw std::invalid_argument("midStride requires two adjacent positive locomotion speeds");
        auto& a = clips_[i];
        const auto& b = clips_[i + 1];
        const auto center = (a.speed * a.duration + b.speed * b.duration) * .5;
        const auto fit = number(clips[i].at("midStride"));
        // Positive quadratic Bezier control length throughout the interval.
        if (fit < center * .5)
            throw std::invalid_argument("midStride must be at least half the average stride");
        a.strideCorrection = 4 * (fit - center);
    }
    if (!profile.contains("events"))
        return;
    const auto& events = profile.at("events");
    if (!events.is_array() || events.size() > 128)
        throw std::invalid_argument("expected at most 128 animation events");
    for (const auto& data : events) {
        fields(data, {"name", "phase", "tag", "minSpeed"});
        const double threshold =
            data.contains("minSpeed") ? number(data.at("minSpeed")) : -std::numeric_limits<double>::infinity();
        events_.push_back({label(data, "name"), data.contains("tag") ? label(data, "tag") : "",
                           unit(data.at("phase"), loop_), threshold});
    }
}

double AnimationPlayer3D::mapped(const Clip& clip, double phase) const {
    if (phase == 1)
        return clip.sync.back();
    const auto i = size_t(std::upper_bound(sync_.begin(), sync_.end(), phase) - sync_.begin()) - 1;
    const double t = (phase - sync_[i]) / (sync_[i + 1] - sync_[i]);
    return std::lerp(clip.sync[i], clip.sync[i + 1], t);
}

AnimationFrame3D AnimationPlayer3D::seekEvent(Mesh& mesh, std::string_view name, double speed) const {
    const Marker* selected = nullptr;
    for (const auto& marker : events_) {
        if (marker.name != name || speed < marker.minSpeed)
            continue;
        if (selected)
            throw std::invalid_argument(model_ + ": ambiguous animation event " + std::string(name) +
                                        ". Use distinct marker names, including for the start and end of a window");
        selected = &marker;
    }
    if (!selected)
        throw std::invalid_argument(model_ + ": no active animation event " + std::string(name));
    return step(mesh, {.phase = selected->phase, .speed = speed, .seconds = 0});
}

AnimationPlayer3D::Pair AnimationPlayer3D::pair(double speed) const {
    const auto next = std::upper_bound(clips_.begin(), clips_.end(), speed,
                                       [](double value, const Clip& clip) { return value < clip.speed; });
    const auto& a = next == clips_.begin() ? *next : *std::prev(next);
    const auto& b = next == clips_.end() ? a : *next;
    return {a, b, &a == &b ? 0 : (speed - a.speed) / (b.speed - a.speed)};
}

float AnimationPlayer3D::sampleTime(const Clip& clip, double phase) const {
    double p = mapped(clip, phase);
    if (loop_ && p >= 1)
        p -= 1;
    return float(p * clip.duration);
}

void AnimationPlayer3D::syncLayers(Mesh& mesh, size_t first, const AnimationBranch3D& branch) const {
    if (model_ != mesh.model)
        throw std::invalid_argument("syncLayers3D model changed");
    if (first > mesh.layers.size() || first > AnimationLayer3D::limit - 2 || first + 1 == mesh.layers.size())
        throw std::invalid_argument("syncLayers3D requires two consecutive slots or a clean append");
    if (!(branch.phase >= 0 && branch.phase <= 1) || !std::isfinite(branch.speed))
        throw std::invalid_argument("syncLayers3D requires phase in [0,1] and finite speed");
    const auto [a, b, weight] = pair(branch.speed);
    const auto make = [&](const Clip& clip, float amount) {
        AnimationLayer3D layer;
        layer.root = branch.root;
        layer.exclude = branch.exclude;
        layer.modelSpaceRotation = branch.modelSpaceRotation;
        layer.loop = loop_;
        layer.speed = 0;
        layer.animation = clip.name;
        layer.time = sampleTime(clip, loop_ && branch.phase == 1 ? 0 : branch.phase);
        layer.weight = branch.enabled ? amount : 0;
        layer.validate();
        return layer;
    };
    // The low clip fully replaces keyed channels in the mask. Applying
    // (1-weight) here would leak the primary pose into the middle of the mix.
    auto left = make(a, 1);
    auto right = make(b, float(weight));
    if (first == mesh.layers.size())
        mesh.layers.resize(first + 2);
    mesh.layers[first] = std::move(left);
    mesh.layers[first + 1] = std::move(right);
}

AnimationFrame3D AnimationPlayer3D::step(Mesh& mesh, const AnimationTick3D& tick) const {
    if (model_ != mesh.model)
        throw std::invalid_argument("animation3D model changed");
    if (!(tick.phase >= 0 && tick.phase <= 1 && tick.seconds >= 0) || !std::isfinite(tick.speed) ||
        !std::isfinite(tick.seconds) || !std::isfinite(tick.rate))
        throw std::invalid_argument("expected phase in [0,1], non-negative seconds and finite playback values");
    const auto [a, b, weight] = pair(tick.speed);
    AnimationFrame3D frame;
    frame.duration = 1 / std::lerp(1 / a.duration, 1 / b.duration, weight);
    const double lengthA = a.speed * a.duration, lengthB = b.speed * b.duration;
    const double linear = std::lerp(lengthA, lengthB, weight);
    if (clips_.front().speed >= 0)
        frame.stride = linear + weight * (1 - weight) * a.strideCorrection;
    double delta = tick.seconds * tick.rate / frame.duration;
    std::array<double, maxSync + 1> travel;
    std::span<const double> distances;
    if (tick.distance) {
        if (*tick.distance < 0 || !std::isfinite(*tick.distance) || clips_.front().speed < 0 || tick.speed < 0)
            throw std::invalid_argument("animation3D distance and speed thresholds must be non-negative");
        if (frame.stride > 0) {
            delta = tick.seconds == 0 ? 0. : *tick.distance * tick.rate / frame.stride;
        } else if (tick.seconds > 0 && *tick.distance > 0)
            throw std::invalid_argument("animation3D travel requires a positive stride");
        // At rest the zero-speed idle continues on the ordinary clock.
    }
    const bool byDistance = tick.distance && linear > 0;
    if (!a.stance.empty() || (byDistance && delta != 0 && sync_.size() > 2)) {
        // Marker gaps share the same unit as support spans. A boot can
        // remain planted for the same distance during a walk and a run,
        // even when the two clips have very different stance fractions.
        const auto mix = [&](double x, double y) {
            return byDistance ? std::lerp(lengthA * x, lengthB * y, weight) / linear : std::lerp(x, y, weight);
        };
        travel[0] = 0;
        for (size_t i = 1; i < sync_.size(); ++i) {
            travel[i] = i + 1 == sync_.size() ? 1. : mix(a.sync[i] - a.sync.front(), b.sync[i] - b.sync.front());
            if (!(travel[i] > travel[i - 1]))
                throw std::invalid_argument("animation3D markers are too close");
        }
        const std::span<const double> path(travel.data(), sync_.size());
        if (byDistance && sync_.size() > 2)
            distances = path;
        frame.stance.reserve(a.stance.size());
        for (size_t i = 0; i < a.stance.size(); ++i) {
            const double end = travel[i] + mix(a.stance[i], b.stance[i]);
            // Unwrap a contact extending across the following marker or
            // cycle seam. A full-cycle idle support remains exactly one.
            frame.stance.push_back(std::clamp(remap(path, sync_, end) - sync_[i], 0., 1.));
        }
    }
    if (!std::isfinite(delta) || (loop_ && std::abs(delta) > 64))
        throw std::invalid_argument("animation3D exceeds 64 cycles in one step");
    const double start = loop_ && tick.phase == 1 ? 0 : tick.phase;
    const auto travelAt = [&](double phase) { return distances.empty() ? phase : remap(sync_, distances, phase); };
    const double origin = travelAt(start);
    double end = distances.empty() ? start + delta : remap(distances, sync_, origin + delta);
    if (!loop_)
        end = std::clamp(end, 0., 1.);
    // Preserve exact marker boundaries across repeated fixed ticks, including
    // when alternate clips have different lengths or the player runs backwards.
    std::optional<double> snapped;
    if (std::abs(delta) > 1.e-10) {
        if (std::abs(end - std::round(end)) < 1.e-12)
            end = std::round(end);
        for (const auto& marker : events_) {
            const double at = (loop_ ? std::floor(end) : 0.) + marker.phase;
            if (std::abs(end - at) < 1.e-12) {
                end = at;
                snapped = marker.phase;
                break;
            }
        }
    }
    frame.cycles = loop_ ? int(std::floor(end)) : 0;
    frame.phase = snapped.value_or(end - frame.cycles);
    frame.finished = !loop_ && (tick.rate < 0 ? frame.phase == 0 : frame.phase == 1);
    if (start != end && !events_.empty()) {
        const auto first = loop_ ? int(std::floor(std::min(start, end))) : 0;
        const auto last = loop_ ? int(std::floor(std::max(start, end))) : 0;
        for (int i = first; i <= last; ++i) {
            for (const auto& marker : events_) {
                const double at = i + marker.phase;
                if (tick.speed < marker.minSpeed)
                    continue;
                if (delta > 0 ? (at <= start || at > end) : (at >= start || at < end))
                    continue;
                if (frame.events.size() == 256)
                    throw std::invalid_argument("animation3D exceeds 256 events in a step");
                frame.events.push_back(
                    {marker.name, marker.tag, marker.phase, std::clamp((travelAt(at) - origin) / delta, 0., 1.)});
            }
        }
        if (frame.events.size() > 1)
            std::stable_sort(frame.events.begin(), frame.events.end(),
                             [](const auto& x, const auto& y) { return x.fraction < y.fraction; });
    }
    frame.hasRootMotion = a.root || (weight > 0 && b.root);
    const auto vertical = [](const Clip& clip) { return clip.root && !clip.root->heights.empty(); };
    frame.hasVerticalRootMotion = vertical(a) || (weight > 0 && vertical(b));
    if (frame.hasRootMotion && start != end) {
        // Evaluate both ends at the *current* weight. Reweighting the previous
        // tick's absolute position would teleport the actor during acceleration.
        const auto relative = [&](const Clip& clip, double phase) {
            if (!clip.root || phase == 0)
                return animation::Planar{};
            const auto at = clip.root->sample(mapped(clip, phase));
            return clip.sync.front() == 0 ? at : clip.root->sample(clip.sync.front()).inverse() * at;
        };
        const auto pose = [&](double phase) {
            const auto base = relative(a, phase);
            return weight > 0 ? base.mix(relative(b, phase), weight) : base;
        };
        auto target = pose(frame.phase);
        if (frame.cycles)
            target = pose(1).repeat(frame.cycles) * target;
        const auto local = pose(start).inverse() * target;
        frame.rootDelta = Vec3(float(local.x), 0, float(local.z));
        frame.yawDelta = local.yaw;
        if (frame.hasVerticalRootMotion) {
            const auto rise = [&](const Clip& clip) {
                if (!vertical(clip))
                    return 0.;
                return clip.root->height(mapped(clip, frame.phase)) + frame.cycles * clip.root->heights.back() -
                       clip.root->height(mapped(clip, start));
            };
            frame.rootDelta.y = float(weight > 0 ? std::lerp(rise(a), rise(b), weight) : rise(a));
        }
    }
    // Runtime::animate still advances independent layers, never these clocks.
    mesh.graph.reset();
    mesh.animation = a.name;
    mesh.time = sampleTime(a, frame.phase);
    mesh.loop = mesh.blendLoop = loop_;
    mesh.speed = mesh.blendSpeed = mesh.fadeSeconds = 0;
    mesh.blendWeight = float(weight);
    if (weight > 0) {
        mesh.blendAnimation = b.name;
        mesh.blendTime = sampleTime(b, frame.phase);
    } else {
        mesh.blendAnimation.clear();
        mesh.blendTime = 0;
    }
    return frame;
}
} // namespace ifscape
