#include <ifscape/motion_matching3d.hpp>
#include "motion_database.hpp"
#include "motion_contacts.hpp"
#include "graph.hpp"
#include "graph_state.hpp"
#include "core/hash.hpp"
#include "runtime/runtime.hpp"
#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace ifscape {
namespace {
using namespace animation;

void validate(const MotionQuery3D& query, double seconds) {
    if (!(seconds >= 0 && seconds <= .25))
        throw std::invalid_argument("motionMatch3D seconds must be in 0..0.25");
    const auto check = [](float value) {
        if (!(std::abs(value) <= 100000))
            throw std::invalid_argument("motionMatch3D query values must be finite and in +/-100000");
    };
    check(query.velocity.x);
    check(query.velocity.y);
    check(query.turnRate);
    if (!(query.contactWeight >= 0 && query.contactWeight <= 1))
        throw std::invalid_argument("motionMatch3D contactWeight must be in 0..1");
    if (query.goal) {
        if (query.trajectory)
            throw std::invalid_argument("motionMatch3D accepts either trajectory or goal");
        const auto& goal = *query.goal;
        check(goal.velocity.x);
        check(goal.velocity.y);
        check(goal.yaw);
        check(goal.acceleration);
        check(goal.turnSpeed);
        if (goal.acceleration < 0 || goal.turnSpeed < 0)
            throw std::invalid_argument("motionMatch3D goal acceleration and turnSpeed must be non-negative");
    }
    if (query.trajectory)
        for (auto point : *query.trajectory)
            for (int i = 0; i < 3; ++i)
                check(point[i]);
    if (query.pose)
        for (const auto& joint : *query.pose)
            for (int i = 0; i < 3; ++i) {
                check(joint.position[i]);
                check(joint.velocity[i]);
            }
}

Vec2 contacts(const MotionFeatures& sample) {
    return {sample[33], sample[34]};
}

// A step can finish a one-shot and enter another track. Only traverse the
// intervals actually played, never the gap skipped by a database search.
struct Markers {
    const MotionDatabase& db;
    MotionMatchFrame3D& frame;
    double seconds, speed;

    void play(const MotionTrack& track, double from, double to, double offset, double span, bool fading,
              double elapsed) const {
        if (track.markers.empty() || from == to || span <= 0)
            return;
        const bool reverse = to < from;
        const double start = from / track.duration, end = to / track.duration;
        const int first = track.next ? 0 : int(std::floor(std::min(start, end))) - 1;
        const int last = track.next ? 0 : int(std::ceil(std::max(start, end)));
        for (const auto& marker : track.markers) {
            if (speed < marker.minSpeed)
                continue;
            const auto phase = reverse ? marker.reversePhase : marker.phase;
            for (int cycle = first; cycle <= last; ++cycle) {
                const auto at = cycle + phase;
                // Snap both comparisons at a fixed-step boundary: the end
                // belongs to this interval, the start to the previous one.
                constexpr double epsilon = 1.e-12;
                if (reverse ? at >= start - epsilon || at < end - epsilon : at <= start + epsilon || at > end + epsilon)
                    continue;
                const double local = span * std::clamp((at - start) / (end - start), 0., 1.);
                if (fading && db.fade > 0 && db.minEventWeight > 0) {
                    const auto t = std::clamp((elapsed + local) / db.fade, 0., 1.);
                    if (t * t * (3 - 2 * t) + 1.e-12 < db.minEventWeight) {
                        ++frame.suppressedEvents;
                        continue;
                    }
                }
                if (frame.events.size() == 256)
                    throw std::invalid_argument("motionMatch3D exceeds 256 events in a step");
                frame.events.push_back(
                    {marker.name, marker.tag, phase, std::clamp((offset + local) / seconds, 0., 1.)});
            }
        }
    }
};

double playbackRate(const MotionDatabase& data, const MotionTrack& clip, const MotionQuery3D& query, double time) {
    const auto& travel = clip.travel;
    if (std::abs(travel.yaw) > 1 && std::abs(query.turnRate) > 1) {
        // Some one-shots contain long holds. Match the turn in the active
        // part of the curve, not the average speed across the entire clip.
        const auto at = std::min(time + .05, clip.turnHold.value_or(clip.duration));
        const auto turn = clip.at(at).yaw - clip.at(time).yaw;
        if (at > time && std::abs(turn) > .1)
            return std::clamp(std::abs(query.turnRate * (at - time) / turn), data.minRate, data.maxRate);
    }
    if (clip.next)
        return 1;
    const double distance = std::hypot(travel.x, travel.z);
    if (distance < .001)
        return 1;
    const auto speed = glm::length(query.velocity);
    if (speed < .001f)
        return 0;
    return std::clamp(speed * clip.duration / distance, data.minRate, data.maxRate);
}

const MatchPlayback* playback(const Mesh& mesh) {
    const auto* state = mesh.graph ? mesh.graph->matching.get() : nullptr;
    return state && state->owner->model == mesh.model ? state : nullptr;
}

std::shared_ptr<const CapturedPose> graphSource(Sockets& sockets, Assets& assets, const Mesh& mesh,
                                                const MotionDatabase& db, MotionQuery3D& entry) {
    auto pose = capturePose(sockets, assets, mesh);
    const auto& rig = sockets.rig(assets, mesh.model);
    const auto point = [&](size_t node) {
        if (node >= rig.nodes.size())
            throw std::invalid_argument("motionMatch3D /nodes: skeleton changed, rebuild the index");
        Vec4 p(0, 0, 0, 1);
        for (int i = int(node); i >= 0; i = rig.nodes[i].parent)
            p = rig.nodes[i].local(pose->main.nodes[i]) * p;
        return Vec3(p);
    };
    // Preserve authored observations. Without a caller-provided pose,
    // use the visible graph phase, not the first matching row in the file.
    // The correction path starts on the actual pre-IK legs. A gameplay
    // observation used to choose a row must never become an IK target.
    pose->feet = std::array{point(db.joints[0]), point(db.joints[1])};
    if (!entry.pose) {
        auto& joints = entry.pose.emplace();
        joints[0].position = pose->feet->at(0);
        joints[1].position = pose->feet->at(1);
        joints[2].position = point(db.joints[2]);
    }
    // An immediate return can interrupt the graph while it still carries
    // the outgoing contact plan. Resume its targets only on the same rig.
    if (const auto& plan = mesh.graph->correction; plan && plan->profile == db.feet)
        pose->contact = plan;
    return pose;
}
} // namespace

MotionMatching3D::MotionMatching3D(const Context& c, const std::string& model, const Json& index) {
    if (!c.session_ || model.empty() || model.starts_with("@"))
        throw std::invalid_argument("motionMatch3D requires an active session and an indexed GLB model");
    try {
        auto& assets = *c.session_->assets;
        const auto& bytes = assets.bytes(model);
        if (!index.contains("modelSha256") ||
            index.at("modelSha256") != sha256({reinterpret_cast<const char*>(bytes.data()), bytes.size()}))
            throw std::invalid_argument("/modelSha256: model mismatch, rebuild with asset motion-index");
        const auto& rig = c.session_->sockets.rig(assets, model);
        data_ = std::make_shared<animation::MotionDatabase>(rig, model, index);
    } catch (const std::exception& e) {
        throw std::invalid_argument("motionMatch3D (" + model + "): " + e.what());
    }
}

size_t MotionMatching3D::size() const {
    return data_->rows.size();
}
const std::array<float, 3>& MotionMatching3D::horizons() const {
    return data_->horizons;
}
std::optional<MotionMatchFrame3D> MotionMatching3D::inspect(const Mesh& mesh) {
    if (auto state = playback(mesh))
        return state->frame;
    return {};
}
void MotionMatching3D::reset(Mesh& mesh) {
    if (mesh.graph && mesh.graph->matching)
        mesh.graph.reset();
}

MotionMatchFrame3D MotionMatching3D::step(const Context& c, Mesh& mesh, const MotionQuery3D& query,
                                          double seconds) const {
    using namespace animation;
    const auto& db = *data_;
    if (!c.session_ || mesh.model != db.model)
        throw std::invalid_argument("motionMatch3D requires an active session and model " + db.model);
    validate(query, seconds);
    if (c.frozen)
        seconds = 0;
    const auto* prior = playback(mesh);
    const bool fresh = !prior || prior->owner != data_;
    const bool handoff =
        fresh && mesh.graph && mesh.graph->owner && mesh.graph->owner->model == mesh.model && seconds < db.fade;
    if (!fresh && seconds == 0) {
        auto frame = prior->frame;
        frame.changed = frame.searched = false;
        frame.events.clear();
        frame.suppressedEvents = 0;
        frame.rootDelta = Vec3(0);
        frame.yawDelta = 0;
        return frame;
    }

    auto state = fresh                         ? std::make_shared<GraphState>()
                 : mesh.graph.use_count() == 1 ? mesh.graph
                                               : std::make_shared<GraphState>(*mesh.graph);
    if (fresh) {
        state->matching = std::make_shared<MatchPlayback>();
        state->matching->owner = data_;
    } else if (state->matching.use_count() != 1) {
        state->matching = std::make_shared<MatchPlayback>(*state->matching);
    }
    auto& player = *state->matching;
    const auto& old = player.frame;
    const auto previous = player.current;
    const auto& outgoing = db.clips[previous];
    auto time = old.time, remaining = seconds;
    Planar prefix;
    std::optional<size_t> active;
    if (!fresh)
        active = previous;
    // Preserve the fractional tick across the end of a non-looping segment.
    const auto outgoingRate = !fresh && outgoing.next ? playbackRate(db, outgoing, query, time) : old.rate;
    const bool end = !fresh && outgoing.next && time + seconds * outgoingRate >= outgoing.duration;
    if (end) {
        prefix = outgoing.at(time).inverse() * outgoing.at(outgoing.duration);
        remaining = std::max(0., seconds - (outgoing.duration - time) / outgoingRate);
        active = outgoing.next;
        time = 0;
    }
    MotionMatchFrame3D frame;
    size_t current = active.value_or(0);
    bool reverseSource = player.reverseSource;
    const bool flip = !fresh && outgoing.bidirectional && old.rate != 0 &&
                      glm::dot(query.velocity, *outgoing.velocity) * old.rate < 0;
    // Search on entering the opposite direction, not every tick if the
    // existing clip still wins (for instance while braking to a stop).
    const bool opposed = !fresh && outgoing.hasOpposite && outgoing.opposes(query.velocity);
    std::shared_ptr<const CapturedPose> entry;
    if (fresh || end || player.untilSearch <= 1.e-8 || flip || (opposed && !player.opposed)) {
        std::optional<MotionQuery3D> observed;
        if (handoff)
            entry = graphSource(c.session_->sockets, *c.session_->assets, mesh, db, observed.emplace(query));
        auto choice = db.choose(observed ? *observed : query, active, time,
                                end ? std::optional{previous} : std::nullopt, remaining, old.rate < 0);
        current = choice.track;
        time = choice.time;
        frame.searched = true;
        frame.changed = choice.change || end;
        if (frame.changed)
            reverseSource = choice.reverseSource;
        frame.decision = std::move(choice.evidence);
        if (end && !choice.change)
            frame.decision.reason = "next";
        if (flip && !choice.change)
            frame.decision.reason = "reverse";
    } else
        frame.decision = old.decision;

    const auto& clip = db.clips[current];
    frame.clip = clip.name;
    frame.duration = clip.duration;
    frame.elapsed = (frame.changed ? 0. : old.elapsed) + remaining;
    frame.rate = playbackRate(db, clip, query, time);
    float travelScale = 1;
    if (clip.stance) {
        // Keep the cadence playable and shorten the spatial stride. A stop
        // transfers to the standing cycle through the usual grounded fade.
        if (frame.rate == db.minRate)
            travelScale =
                std::min(1.f, float(glm::length(query.velocity) / (frame.rate * glm::length(*clip.velocity))));
        float target = travelScale;
        if (query.goal) {
            const auto requested = glm::length(query.goal->velocity);
            if (requested >= db.minRate * glm::length(*clip.velocity))
                target = 1;
            else if (requested < .001f && !frame.changed)
                target = old.strideScale;
        }
        frame.strideScale = target;
        if (!frame.changed) {
            const auto cap = float(seconds * 4);
            frame.strideScale =
                !frame.rate ? old.strideScale : std::clamp(target, old.strideScale - cap, old.strideScale + cap);
        }
    }
    if (clip.backwards(query.velocity))
        frame.rate = -frame.rate;
    const auto next = time + frame.rate * remaining;
    frame.time = clip.clock(next);
    frame.phase = frame.time / clip.duration;
    auto step = clip.at(time).inverse() * clip.at(clip.next ? frame.time : next);
    step.x *= travelScale;
    step.z *= travelScale;
    const auto travel = prefix * step;
    frame.rootDelta = {float(travel.x), 0, float(travel.z)};
    frame.yawDelta = travel.yaw;
    frame.support = contacts(db.sample(current, frame.time));

    const bool fading = handoff || (!fresh && (frame.changed || state->transition));
    if (seconds > 0 && (!clip.markers.empty() || (end && !outgoing.markers.empty()))) {
        Markers markers{db, frame, seconds, glm::length(query.velocity)};
        if (end)
            markers.play(outgoing, old.time, outgoing.duration, 0, seconds - remaining, bool(state->transition),
                         old.elapsed);
        const double played = clip.next && next > clip.duration ? (clip.duration - time) / frame.rate : remaining;
        markers.play(clip, time, clip.next ? frame.time : next, seconds - remaining, played, fading,
                     frame.elapsed - remaining);
        if (frame.events.size() > 1)
            std::stable_sort(frame.events.begin(), frame.events.end(),
                             [](const auto& a, const auto& b) { return a.fraction < b.fraction; });
    }
    player.opposed = !fresh && previous == current ? opposed : clip.hasOpposite && clip.opposes(query.velocity);
    player.reverseSource = reverseSource;

    std::shared_ptr<PoseTransition> transition;
    const auto source = frame.changed ? previous : player.previous;
    auto rate = frame.changed ? old.rate : player.sourceRate;
    if (player.reverseSource && frame.elapsed < db.fade) {
        // Continue the fading pose along the displacement the controller
        // actually accepted. Only the incoming native clip owns root motion.
        const auto axis = *db.clips[source].velocity;
        rate = std::clamp(double(glm::dot(query.velocity, axis) / glm::dot(axis, axis)), -db.maxRate, db.maxRate);
    }
    auto support = frame.changed ? old.support : player.sourceSupport;
    if (fading && frame.elapsed < db.fade) {
        transition = std::make_shared<PoseTransition>();
        frame.from = handoff ? mesh.animation : frame.changed ? db.clips[source].name : old.from;
        const auto alpha = float(frame.elapsed / db.fade);
        transition->weight = frame.fadeWeight = alpha * alpha * (3 - 2 * alpha);
        if (entry)
            transition->capture = std::move(entry);
        else if (state->transition && frame.changed)
            transition->capture = capturePose(c.session_->sockets, *c.session_->assets, mesh);
        else if (state->transition && state->transition->capture)
            transition->capture = state->transition->capture;
        else {
            const auto& from = db.clips[source];
            const auto at = frame.changed ? old.time : state->transition->time;
            transition->animation = from.name;
            transition->loop = !from.next;
            transition->time = float(from.clock(at + seconds * rate));
            if (from.stance && (frame.changed ? mesh.blendWeight : state->transition->blendWeight) > 0) {
                const auto& idle = db.clips[*from.stance];
                const auto clock = frame.changed ? mesh.blendTime : state->transition->blendTime;
                transition->blendAnimation = idle.name;
                transition->blendTime = float(idle.clock(clock + seconds));
                transition->blendWeight = frame.changed ? mesh.blendWeight : state->transition->blendWeight;
                transition->blendLoop = true;
            }
            support = contacts(db.sample(source, transition->time));
        }
        frame.support = glm::mix(support, frame.support, frame.fadeWeight);
    }

    mesh.animation = clip.name;
    mesh.time = float(frame.time);
    mesh.loop = !clip.next;
    mesh.blendAnimation.clear();
    mesh.speed = mesh.blendSpeed = mesh.blendTime = mesh.blendWeight = mesh.fadeSeconds = 0;
    if (frame.strideScale < 1) {
        const auto& idle = db.clips[*clip.stance];
        mesh.blendAnimation = idle.name;
        mesh.blendTime = float(idle.clock(frame.elapsed));
        mesh.blendWeight = 1 - frame.strideScale;
        mesh.blendLoop = true;
    }
    player.current = current;
    player.previous = source;
    player.sourceRate = rate;
    player.sourceSupport = support;
    player.untilSearch = (frame.searched ? db.interval : player.untilSearch) - remaining;
    // A sustained turn needs a new step when both feet plant. Keep the
    // regular search cadence if the controller will stop before then.
    if (clip.turnHold && time < *clip.turnHold && frame.time >= *clip.turnHold &&
        query.turnRate * clip.travel.yaw > 0 && player.untilSearch > 0) {
        const auto continuing = [&](float angle) {
            return angle * query.turnRate > player.untilSearch * query.turnRate * query.turnRate;
        };
        if ((!query.goal || continuing(query.goal->yaw)) &&
            (!query.trajectory || continuing(query.trajectory->front().z)))
            player.untilSearch = 0;
    }
    player.frame = std::move(frame);
    state->transition = std::move(transition);
    planContacts(*state, query, seconds);
#ifndef IFSCAPE_RELEASE
    state->evaluatedAt = c.frame;
#endif
    mesh.graph = std::move(state);
    return player.frame;
}
} // namespace ifscape
