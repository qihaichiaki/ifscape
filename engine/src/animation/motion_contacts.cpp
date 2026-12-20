#include "motion_contacts.hpp"
#include "graph_state.hpp"
#include "motion_database.hpp"
#include <algorithm>
#include <cmath>

namespace ifscape::animation {
namespace {
Vec2 flat(Vec3 v) {
    return {v.x, v.z};
}
Vec3 point(const MotionFeatures& frame, size_t side) {
    return {frame[3 * side], frame[3 * side + 1], frame[3 * side + 2]};
}
Vec2 rotate(Vec2 v, float degrees) {
    const auto a = glm::radians(degrees);
    const auto c = std::cos(a), s = std::sin(a);
    return {c * v.x + s * v.y, c * v.y - s * v.x};
}
Vec2 limited(Vec2 v, float cap) {
    const float n = glm::length(v);
    return n > cap ? v * (cap / n) : v;
}

// This short forecast is in the current actor's coordinates. Unlike search
// features it keeps the pending body rotation to project a world touchdown.
Vec3 advance(const MotionQuery3D& query, const MotionDatabase& db, float lead) {
    if (query.trajectory) {
        Vec3 previous{0};
        float at = 0;
        for (size_t i = 0; i < db.horizons.size(); ++i) {
            const auto t = db.horizons[i];
            const auto end = (*query.trajectory)[i];
            if (lead <= t)
                return glm::mix(previous, end, (lead - at) / (t - at));
            previous = end;
            at = t;
        }
        return previous;
    }
    if (!query.goal)
        return Vec3(query.velocity, query.turnRate) * lead;
    const auto& goal = *query.goal;
    Vec2 travel{0}, velocity = query.velocity;
    const int count = std::max(1, int(std::ceil(lead * 60 - .0001f)));
    const auto step = lead / count;
    for (int i = 0; i < count; ++i) {
        velocity += limited(goal.velocity - velocity, step * goal.acceleration);
        travel += velocity * step;
    }
    const auto limit = lead * goal.turnSpeed;
    return Vec3(travel, std::clamp(goal.yaw, -limit, limit));
}
} // namespace

void planContacts(GraphState& state, const MotionQuery3D& query, double seconds) {
    auto& playback = *state.matching;
    const auto& db = *playback.owner;
    if (!db.feet || !query.contactWeight) {
        state.correction.reset();
        return;
    }
    auto& frame = playback.frame;
    const auto& config = *db.feet;
    const auto& clip = db.clips[playback.current];
    const auto& blend = state.transition;
    const auto step = float(seconds);
    const bool ready = bool(state.correction) && step <= .10f;
    if (!ready)
        state.correction = std::make_shared<MotionCorrection>();
    else if (state.correction.use_count() > 1)
        state.correction = std::make_shared<MotionCorrection>(*state.correction);
    auto& plan = *state.correction;
    plan.profile = db.feet;
    plan.transition = bool(blend);
    plan.weight = frame.contactWeight = query.contactWeight;
    const auto sample = db.sample(playback.current, frame.time);
    const auto from = blend && !blend->capture ? db.sample(playback.previous, blend->time) : sample;
    const auto next = frame.time + config.lead * frame.rate;
    const auto future =
        db.sample(playback.current, clip.next ? std::min(next, clip.duration) : std::fmod(next, clip.duration));
    const auto move = advance(query, db, config.lead);
    const auto speed = glm::length(query.velocity) + .4f * std::abs(glm::radians(query.turnRate));
    const auto radius = config.maxShift * glm::smoothstep(0.f, 1.f, speed);
    const float w = frame.fadeWeight;
    for (size_t side = 0; side < 2; ++side) {
        auto& history = plan.legs[side];
        if (frame.changed)
            history.captured = history.authored;
        const auto a = blend && blend->capture && ready ? history.captured : point(from, side);
        const auto b = point(sample, side);
        // Blending rotations can sweep a lifted foot below the floor. Use
        // the two unblended contact paths, with XZ settling before touchdown
        // and leaving after lift-off. Interrupted fades retain the old path.
        history.authored = glm::mix(a, b, w);
        const float progress = w + .48f * w * (1 - w) * std::clamp((a.y - b.y) / .1f, -1.f, 1.f);
        const auto horizontal = flat(glm::mix(a, b, progress));
        history.authored.x = horizontal.x;
        history.authored.z = horizontal.y;
        const auto level = config.legs[side].sole;
        const auto height = history.authored.y - level;
        const auto low = 1 - glm::smoothstep(.007f, .045f, height);
        frame.support[int(side)] *= glm::mix(1.f, low, plan.weight);

        // Transport the last anchor by the inverse motion accepted by the
        // controller. A lead towards the next support distributes the reach
        // before actual contact, including during a moving turn.
        const auto anchor = rotate(flat(history.target), -query.turnRate * step) - query.velocity * step;
        auto shift = limited(anchor - horizontal, radius) * low;
        if (config.lead > 0) {
            const auto landing = rotate(flat(point(future, side)), move.z) + Vec2(move);
            const auto approach = .55f * std::max(0.f, future[33 + side] - low);
            shift += limited((landing - horizontal) * approach, radius);
        }
        if (ready) {
            // Limit the corrective offset while running. Near a stop limit
            // the planted point in world space instead: a shrinking reach
            // radius or a fast outgoing clip must not pull it across the floor.
            const auto swing = limited(history.shift + limited(shift - history.shift, step * 2.4f), config.maxShift);
            const auto holding = low * (1 - glm::smoothstep(.4f, 1.4f, speed));
            const auto pivot = anchor - horizontal;
            const auto release = .12f + .22f * glm::smoothstep(.075f, .2f, glm::length(pivot));
            const auto settle = pivot + limited(swing - pivot, step * release);
            history.shift = limited(glm::mix(swing, settle, holding), config.maxShift);
        }
        const auto target = horizontal + history.shift;
        history.target = {target.x, std::max(level - .01f, history.authored.y), target.y};
        frame.footOffsets[side] = history.shift * plan.weight;
    }
}
} // namespace ifscape::animation
