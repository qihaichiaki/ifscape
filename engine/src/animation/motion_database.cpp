#include "motion_database.hpp"
#include "motion_contacts.hpp"
#include "rig.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

namespace ifscape::animation {
namespace {
constexpr std::array<std::string_view, 6> groups{"pose", "poseVelocity", "velocity", "turn", "path", "facing"};
constexpr size_t blockLength = 16;

void expect(bool ok, const std::string& where, std::string_view why) {
    if (!ok)
        throw std::invalid_argument(where + ": " + std::string(why));
}
void fields(const Json& data, const std::string& where, std::initializer_list<std::string_view> known) {
    expect(data.is_object(), where, "expected an object");
    for (const auto& [key, value] : data.items())
        expect(std::find(known.begin(), known.end(), key) != known.end(), where + "/" + key, "unknown field");
}
double number(const Json& object, std::string_view key, double low, double high, const std::string& where) {
    const auto it = object.find(key);
    if (it != object.end() && it->is_number()) {
        const double n = it->get<double>();
        if (n >= low && n <= high)
            return n;
    }
    throw std::invalid_argument(where + "/" + std::string(key) + ": expected " + std::to_string(low) + ".." +
                                std::to_string(high));
}
std::string label(const Json& value, const std::string& where) {
    const auto* text = value.get_ptr<const std::string*>();
    expect(text && !text->empty() && text->size() <= 256 && text->find('\0') == std::string::npos, where,
           "expected a name of 1..256 bytes");
    return *text;
}
template <size_t N> void vector(const Json& value, std::array<float, N>& target, const std::string& where) {
    expect(value.is_array() && value.size() == N, where, "expected " + std::to_string(N) + " numbers");
    for (size_t i = 0; i < N; ++i) {
        const auto& n = value[i];
        if (!n.is_number() || !(std::abs(n.get<double>()) <= 100000))
            throw std::invalid_argument(where + "/" + std::to_string(i) + ": expected a finite number in +/-100000");
        target[i] = n.get<float>();
    }
}
} // namespace

MotionDatabase::MotionDatabase(const Rig& rig, const std::string& file, const Json& index) : model(file) {
    fields(index, "",
           {"version", "modelSha256", "nodes", "sampleRate", "horizons", "weights", "scales", "settings", "clips",
            "feet"});
    expect(index.contains("version") && index.at("version").is_number_integer() && index.at("version") == 1, "/version",
           "expected motion-index version 1");
    for (const auto* key : {"nodes", "horizons", "settings", "weights", "scales", "clips"})
        expect(index.contains(key), std::string("/") + key, "missing required field");
    const auto& nodes = index.at("nodes");
    expect(nodes.is_array() && nodes.size() == 3, "/nodes", "expected left, right and hips");
    std::set<size_t> seen;
    const auto bind = [&](const std::string& key, const std::string& path) {
        size_t node;
        try {
            node = rig.resolve(key, file);
        } catch (const std::invalid_argument& e) {
            throw std::invalid_argument(path + ": " + e.what());
        }
        expect(seen.insert(node).second, path, "duplicate pose node " + key);
        return node;
    };
    for (size_t i = 0; i < 3; ++i) {
        const auto path = "/nodes/" + std::to_string(i);
        joints[i] = bind(label(nodes[i], path), path);
    }
    const double fps = number(index, "sampleRate", 10, 120, "");
    expect(index.at("sampleRate").is_number_integer(), "/sampleRate", "expected integer samples per second");
    vector(index.at("horizons"), horizons, "/horizons");
    expect(horizons[0] >= .04f && horizons[0] < horizons[1] && horizons[1] < horizons[2] && horizons[2] <= 2,
           "/horizons", "expected three increasing future times in 0.04..2 seconds");
    const auto& settings = index.at("settings");
    fields(settings, "/settings", {"interval", "fade", "bias", "minRate", "maxRate", "minEventWeight"});
    if (settings.contains("minEventWeight"))
        minEventWeight = number(settings, "minEventWeight", 0, 1, "/settings");
    interval = number(settings, "interval", 0, 1, "/settings");
    fade = number(settings, "fade", 0, 1, "/settings");
    bias = number(settings, "bias", 0, 100, "/settings");
    minRate = number(settings, "minRate", .05, 1, "/settings");
    maxRate = number(settings, "maxRate", 1, 4, "/settings");
    const auto& weights = index.at("weights");
    const auto& scales = index.at("scales");
    for (size_t i = 0; i < groups.size(); ++i) {
        const auto scale = number(scales, groups[i], 1.e-5, 1.e6, "/scales");
        factors[i] = number(weights, groups[i], 0, 100, "/weights") / (scale * scale);
    }
    expect(weights.size() == groups.size() && scales.size() == groups.size(), "/weights",
           "unexpected weight or normalization channel");
    expect(std::any_of(factors.begin(), factors.end(), [](double n) { return n > 0; }), "/weights",
           "enable at least one channel");

    const auto& tracks = index.at("clips");
    expect(tracks.is_array() && !tracks.empty() && tracks.size() <= 256, "/clips", "expected 1..256 clips");
    std::map<std::string, size_t> mapped;
    size_t count = 0;
    for (size_t i = 0; i < tracks.size(); ++i) {
        const auto path = "/clips/" + std::to_string(i);
        const auto& data = tracks[i];
        fields(data, path, {"clip", "duration", "velocity", "next", "rows", "stance", "bidirectional", "events"});
        expect(data.contains("clip"), path + "/clip", "missing clip name");
        expect(data.contains("rows"), path + "/rows", "missing samples");
        auto& track = clips.emplace_back();
        track.name = label(data.at("clip"), path + "/clip");
        expect(mapped.emplace(track.name, i).second, path, "duplicate clip " + track.name);
        const auto found = rig.clips().find(track.name);
        expect(found != rig.clips().end(), path, "unknown clip " + track.name);
        expect(!found->second.root || found->second.root->heights.empty(), path,
               "motion matching requires a planar trajectory. Extract this clip without --vertical");
        track.duration = number(data, "duration", .025, 600, path);
        expect(std::abs(track.duration - found->second.duration) < 1.e-4, path + "/duration",
               "clip changed, rebuild the motion index");
        if (data.contains("velocity")) {
            std::array<float, 2> v;
            vector(data.at("velocity"), v, path + "/velocity");
            expect(std::max(std::abs(v[0]), std::abs(v[1])) <= 1000, path + "/velocity", "velocity exceeds 1000");
            track.velocity = Vec2(v[0], v[1]);
        } else {
            track.root = found->second.root;
            expect(bool(track.root), path, "missing root trajectory or explicit in-place velocity");
        }
        track.travel = track.at(track.duration);
        const auto& samples = data.at("rows");
        track.first = count;
        track.intervals = std::max<size_t>(2, size_t(std::ceil(track.duration * fps - 1.e-5)));
        expect(samples.is_array() && samples.size() == track.intervals + 1, path + "/rows",
               "sample count disagrees with duration and sampleRate");
        count += samples.size();
        expect(count <= 65536, path + "/rows", "motion index exceeds 65536 samples");
    }
    rows.resize(count);
    for (size_t i = 0; i < tracks.size(); ++i) {
        const auto path = "/clips/" + std::to_string(i);
        const auto& data = tracks[i];
        auto& track = clips[i];
        if (data.contains("next")) {
            const auto target = label(data.at("next"), path + "/next");
            const auto next = mapped.find(target);
            expect(next != mapped.end() && !tracks[next->second].contains("next"), path + "/next",
                   "one-shots must finish in an indexed loop");
            track.next = next->second;
        }
        if (data.contains("bidirectional")) {
            expect(data.at("bidirectional").is_boolean(), path + "/bidirectional", "expected boolean");
            track.bidirectional = data.at("bidirectional").get<bool>();
            expect(!track.bidirectional || (track.velocity && track.moves() && !track.next), path + "/bidirectional",
                   "expected a moving, constant velocity loop");
        }
        if (data.contains("events")) {
            const auto& events = data.at("events");
            expect(events.is_array() && events.size() <= 128, path + "/events", "expected up to 128 markers");
            for (size_t j = 0; j < events.size(); ++j) {
                const auto at = path + "/events/" + std::to_string(j);
                const auto& value = events[j];
                fields(value, at, {"name", "tag", "phase", "reversePhase", "minSpeed"});
                expect(value.contains("name"), at + "/name", "missing marker name");
                auto& marker = track.markers.emplace_back();
                marker.name = label(value.at("name"), at + "/name");
                if (value.contains("tag"))
                    marker.tag = label(value.at("tag"), at + "/tag");
                marker.phase = number(value, "phase", 0, 1, at);
                expect(track.next || marker.phase < 1, at + "/phase", "use phase zero at the loop seam");
                marker.reversePhase = marker.phase;
                if (value.contains("reversePhase")) {
                    marker.reversePhase = number(value, "reversePhase", 0, 1, at);
                    expect(track.bidirectional && marker.reversePhase < 1, at + "/reversePhase",
                           "choose a phase in [0,1) on a bidirectional loop");
                }
                if (value.contains("minSpeed"))
                    marker.minSpeed = number(value, "minSpeed", 0, 1000, at);
            }
        }
        if (data.contains("stance")) {
            const auto name = label(data.at("stance"), path + "/stance");
            const auto idle = mapped.find(name);
            expect(track.velocity && track.moves() && !track.next && idle != mapped.end() &&
                       !tracks[idle->second].contains("next") && clips[idle->second].velocity == Vec2(0),
                   path + "/stance", "a moving velocity loop needs an indexed stationary [0,0] loop");
            track.stance = idle->second;
        }
        const auto& samples = data.at("rows");
        for (size_t j = 0; j < samples.size(); ++j) {
            auto& row = rows[track.first + j];
            const auto at = path + "/rows/" + std::to_string(j);
            vector(samples[j], row, at);
            expect(row[33] >= 0 && row[33] <= 1 && row[34] >= 0 && row[34] <= 1, at, "foot support must be in 0..1");
            for (size_t k = 27; k < 33; k += 2)
                expect(std::abs(row[k] * row[k] + row[k + 1] * row[k + 1] - 1) < .001f, at,
                       "expected a unit facing direction");
        }
        // A turn may be authored with a standing tail before the next
        // loop. Find its last double-support hold once. A pause between
        // two steps in the same turn is not a safe point to restart.
        if (track.next && track.root && !track.moves() && std::abs(track.travel.yaw) > 1 &&
            !clips[*track.next].moves()) {
            double phase = 1;
            for (auto key = track.root->keys.rbegin(); key != track.root->keys.rend(); ++key) {
                if (std::abs(key->pose.yaw - track.travel.yaw) > .001 ||
                    std::hypot(key->pose.x - track.travel.x, key->pose.z - track.travel.z) > .001)
                    break;
                phase = key->phase;
            }
            for (size_t j = track.intervals; j > 0; --j) {
                const auto& row = rows[track.first + j];
                if (row[33] < .8f || row[34] < .8f) {
                    phase = std::max(phase, double(j + 1) / track.intervals);
                    break;
                }
            }
            if (phase < 1)
                track.turnHold = phase * track.duration;
        }
        // The terminal sample supports interpolation, never a duplicate candidate.
        for (size_t j = track.first; j < track.first + track.intervals; j += blockLength) {
            auto& block = blocks.emplace_back();
            block.track = i;
            block.begin = j;
            block.end = std::min(j + blockLength, track.first + track.intervals);
            block.low.fill(std::numeric_limits<float>::infinity());
            block.high.fill(-std::numeric_limits<float>::infinity());
            for (size_t k = j; k < block.end; ++k)
                for (size_t d = 0; d < block.low.size(); ++d) {
                    block.low[d] = std::min(block.low[d], rows[k][18 + d]);
                    block.high[d] = std::max(block.high[d], rows[k][18 + d]);
                }
        }
    }
    // Record directions with a real counterpart once per index, only
    // after resolving one-shots. Pose-only searches keep their cadence.
    if (factors[2] > 0 || factors[4] > 0)
        for (auto& track : clips)
            if (track.velocity && !track.next && track.moves())
                track.hasOpposite = std::any_of(clips.begin(), clips.end(), [&](const MotionTrack& other) {
                    return other.opposes(*track.velocity);
                });
    if (index.contains("feet")) {
        const auto& config = index.at("feet");
        fields(config, "/feet", {"left", "right", "lead", "maxShift", "settle"});
        auto binding = std::make_shared<MotionFeet>();
        binding->lead = float(number(config, "lead", 0, .3, "/feet"));
        binding->maxShift = float(number(config, "maxShift", 0, 2, "/feet"));
        expect(!config.contains("settle") || config.at("settle").is_boolean(), "/feet/settle", "expected boolean");
        binding->settle = config.value("settle", false);
        std::vector<float> heights;
        for (size_t side = 0; side < 2; ++side) {
            const auto* key = side ? "right" : "left";
            const auto path = std::string("/feet/") + key;
            auto& leg = binding->legs[side];
            expect(config.contains(key), path, "missing ankle name");
            leg.point = nodes[side].get<std::string>();
            const auto& mapping = config.at(key);
            if (mapping.is_object()) {
                fields(mapping, path, {"hip", "knee", "ankle"});
                const auto pivot = [&](const char* field, std::string& name) {
                    const auto at = path + "/" + field;
                    expect(mapping.contains(field), at, "missing leg joint");
                    name = label(mapping.at(field), at);
                    return bind(name, at);
                };
                const auto hip = pivot("hip", leg.hip);
                const auto knee = pivot("knee", leg.knee);
                const auto ankle = pivot("ankle", leg.ankle);
                const auto& tree = rig.hierarchy;
                expect(tree.ancestor(hip, knee) && tree.ancestor(knee, ankle) && tree.ancestor(ankle, joints[side]),
                       path, "expected hip -> knee -> ankle -> contact on one limb");
            } else {
                leg.ankle = label(mapping, path);
                const auto ankle = bind(leg.ankle, path);
                const auto knee = rig.nodes[ankle].parent;
                expect(rig.nodes[joints[side]].parent == int(ankle) && knee >= 0 && rig.nodes[knee].parent >= 0, path,
                       "expected a direct leg, or provide hip, knee, ankle for a chain with helpers");
            }
            // A planted reference is more robust than the absolute minimum:
            // the authored sprint itself can briefly dip below the floor.
            heights.clear();
            for (const auto& row : rows)
                if (row[33 + side] >= .85f)
                    heights.push_back(row[1 + side * 3]);
            expect(!heights.empty(), path, "no confident support sample, include a standing clip or omit feet");
            const auto middle = heights.begin() + heights.size() / 2;
            std::nth_element(heights.begin(), middle, heights.end());
            leg.sole = *middle;
        }
        feet = std::move(binding);
    }
}

bool MotionTrack::opposes(Vec2 direction) const {
    if (!velocity || next || !moves())
        return false;
    // Within 30 degrees of the opposite axis, excluding a true stop.
    const auto speed2 = glm::dot(direction, direction), dot = glm::dot(direction, *velocity);
    return speed2 >= 1.e-6f && dot < 0 && dot * dot >= .75f * speed2 * glm::dot(*velocity, *velocity);
}

double MotionTrack::clock(double time) const {
    if (next)
        return std::clamp(time, 0., duration);
    const auto wrapped = std::fmod(time, duration);
    return wrapped < 0 ? wrapped + duration : wrapped;
}

Planar MotionTrack::at(double time) const {
    if (velocity)
        return {time * velocity->x, time * velocity->y, 0.};
    return root->sample(time / duration);
}

MotionFeatures MotionDatabase::sample(size_t track, double time) const {
    const auto& clip = clips[track];
    const double at = std::clamp(time / clip.duration, 0., 1.) * clip.intervals;
    const auto i = std::min(size_t(at), clip.intervals - 1);
    const auto& a = rows[clip.first + i];
    const auto& b = rows[clip.first + i + 1];
    MotionFeatures result;
    for (size_t j = 0; j < a.size(); ++j)
        result[j] = std::lerp(a[j], b[j], float(at - i));
    return result;
}
} // namespace ifscape::animation
